import collections.abc
import keyword
import re
from collections import UserDict
from configparser import ConfigParser
from io import StringIO
from pathlib import Path
from typing import Any, Dict, List, Mapping, Tuple, TypeVar, Union
from weakref import WeakKeyDictionary

import pydantic_core

from confit.draft import Draft
from confit.errors import (
    ConfitValidationError,
    CyclicReferenceError,
    MissingReference,
    remove_lib_from_traceback,
)
from confit.utils.collections import flatten_sections, join_path, split_path
from confit.utils.eval import safe_eval
from confit.utils.settings import is_debug
from confit.utils.xjson import Reference, dumps, loads

RESOLVED_TO_CONFIG = WeakKeyDictionary()
RESOLVED_TO_CONFIGS = WeakKeyDictionary()

Loc = Tuple[Union[int, str]]
T = TypeVar("T")

ID = r"[^\d\W]\w*"
UNQUOTED_ID = rf"(?<![\'\"\w]){ID}(?![\'\"\w])"
PATH_PART = rf"(?:'{ID}(?:[.]{ID})+'|\"{ID}(?:[.]{ID})+\"|{UNQUOTED_ID})"
PATH = rf"{UNQUOTED_ID}(?:[.]{PATH_PART})*"
STRING = r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\""


class DynamicLocals(UserDict):
    def __init__(self, mapping, root, resolved_locs, get):
        super().__init__()
        self.name_to_parts = {v: k for k, v in mapping.items()}
        self.root = root
        self.resolved_locs = resolved_locs
        self.get = get

    def __getitem__(self, item):
        if not isinstance(item, str):
            raise KeyError(item)
        if item.startswith("__"):
            raise KeyError(item)
        current = self.root
        parts = self.name_to_parts[item]
        for part in parts:
            current = current[part]
        if id(current) not in self.resolved_locs:
            resolved = self.get(current, parts)
        else:
            resolved = self.resolved_locs[id(current)]
        return resolved


class Config(dict):
    """
    The configuration system consists of a supercharged dict, the `Config` class,
    that can be used to read and write to `cfg` files, interpolate variables and
    instantiate components through the registry with some special `@factory` keys.
    A cfg file can be used directly as an input to a CLI-decorated function.
    """

    def __init__(self, *args: Any, **kwargs: Any):
        """
        A new config object can be instantiated either from a dict as a positional
        argument, or from keyword arguments. Only one of these two options can be
        used at a time.

        Parameters
        ----------
        args: Any
        kwargs: Any
        """
        if len(args) == 1 and isinstance(args[0], dict):
            assert len(kwargs) == 0
            kwargs = args[0]
        super().__init__(kwargs)

    @classmethod
    def from_cfg_str(cls, s: str, resolve: bool = False, registry: Any = None) -> Any:
        """
        Load a config object from a config string

        Parameters
        ----------
        s: Union[str, Path]
            The cfg config string
        resolve
            Whether to resolve sections with '@' keys
        registry
            Optional registry to resolve from.
            If None, the default registry will be used.

        Returns
        -------
        Config
        """
        parser = ConfigParser(interpolation=None)
        parser.optionxform = str
        parser.read_string(s)

        config = Config()

        for section in parser.sections():
            parts = split_path(section)
            current = config
            for part in parts:
                if part not in current:
                    current[part] = current = Config()
                else:
                    current = current[part]

            current.clear()
            for k, v in parser.items(section):
                current[loads(k)] = loads(v)

        if resolve:
            return config.resolve(registry=registry)

        return config

    @classmethod
    def from_yaml_str(cls, s: str, resolve: bool = False, registry: Any = None) -> Any:
        import yaml

        class ConfitYamlLoader(yaml.SafeLoader):
            def construct_object(self, x, deep=False):
                if isinstance(x, yaml.ScalarNode):
                    # YAML already decoded quoted strings, so we keep them as is
                    if x.style == '"' or x.style == "'":
                        return x.value
                    return loads(x.value)
                return super().construct_object(x, deep)

        def wrap_mapping(obj):
            if isinstance(obj, Mapping):
                return Config({k: wrap_mapping(v) for k, v in obj.items()})
            if isinstance(obj, list):
                return [wrap_mapping(v) for v in obj]
            if isinstance(obj, tuple):
                return tuple(wrap_mapping(v) for v in obj)
            return obj

        stream = StringIO(s)
        config = wrap_mapping(yaml.load(stream, Loader=ConfitYamlLoader))
        if resolve:
            return config.resolve(registry=registry)

        return config

    @classmethod
    def from_disk(
        cls, path: Union[str, Path], resolve: bool = False, registry: Any = None
    ) -> "Config":
        """
        Load a config object from a '.cfg' file

        Parameters
        ----------
        path: Union[str, Path]
            The path to the config object
        resolve
            Whether to resolve mappings with '@' keys
        registry
            Optional registry to resolve from.
            If None, the default registry will be used.

        Returns
        -------
        Config
        """
        s = Path(path).read_text(encoding="utf-8")
        path_str = str(path)
        if path_str.endswith(".yaml") or path_str.endswith(".yml"):
            return cls.from_yaml_str(s, resolve=resolve, registry=registry)
        else:
            return cls.from_cfg_str(s, resolve=resolve, registry=registry)

    from_str = from_cfg_str

    def to_disk(self, path: Union[str, Path]):
        """
        Export a config to the disk (usually to a .cfg file)

        Parameters
        ----------
        path: Union[str, path]
        """
        path_str = str(path)
        if path_str.endswith(".yaml") or path_str.endswith(".yml"):
            s = self.to_yaml_str()
        else:
            s = Config.to_str(self)
        Path(path).write_text(s, encoding="utf-8")

    def serialize(self: Any):
        """
        Try to convert non-serializable objects using the RESOLVED_TO_CONFIG object
        back to their original catalogue + params form

        Objects can set `__confit_serialization_origin__` to `"first"` to use
        their first recorded origin instead of the latest origin, ie the call to
        their own constructor rather than to a function that returned them

        We try to preserve referential equalities between non dict/list/tuple
        objects by serializing subsequent references to the same object as references
        to its first occurrence in the tree. Since a reference from inside a list to
        an item of that same list cannot be resolved, we write a copy instead.

        ```python
        a = A()  # serializable object
        cfg = {"a": a, "b": a}
        print(Config.serialize(cfg))
        # Out: {"a": {...}, "b": Reference("a")}
        ```

        Returns
        -------
        Config
        """
        refs = {}

        # Temp memory to avoid objects being garbage collected
        mem = []

        def is_simple(o):
            return o is None or isinstance(o, (str, int, float, bool, Reference))

        def rec(o: Any, path: Loc = ()):
            if id(o) in refs:
                target = refs[id(o)]
                # Resolving `${l[0]}` from inside `l` resolves the whole list `l`
                # while it is being built, so in this case we write a copy
                in_same_list = any(
                    isinstance(part, int) and path[:i] == target[:i]
                    for i, part in enumerate(target)
                )
                if not in_same_list:
                    # Since `a.0` is not a valid python expression, we write the
                    # parts after the first list index as subscripts, e.g.
                    # `${a.b[0]['c']}`
                    idx = next(
                        (i for i, part in enumerate(target) if isinstance(part, int)),
                        len(target),
                    )
                    return Reference(
                        join_path(target[:idx])
                        + "".join(f"[{part!r}]" for part in target[idx:])
                    )
            if is_simple(o):
                return o
            if isinstance(o, collections.abc.Mapping):
                items = sorted(
                    o.items(),
                    key=lambda x: 1
                    if (
                        is_simple(x[1])
                        or isinstance(x[1], (collections.abc.Mapping, list, tuple))
                    )
                    else 0,
                )
                serialized = {k: rec(v, (*path, k)) for k, v in items}
                serialized = {k: serialized[k] for k in o.keys()}
                mem.append(o)
                refs.setdefault(id(o), path)
                if isinstance(o, Config):
                    serialized = Config(serialized)
                return serialized
            if isinstance(o, (list, tuple)):
                mem.append(o)
                refs.setdefault(id(o), path)
                return type(o)(rec(v, (*path, i)) for i, v in enumerate(o))
            cfg = None
            try:
                try:
                    origins = RESOLVED_TO_CONFIGS[o]
                    origin = getattr(o, "__confit_serialization_origin__", "last")
                    origin_config = origins[0] if origin == "first" else origins[-1]
                except KeyError:
                    origin_config = RESOLVED_TO_CONFIG[o]
                cfg = (cfg or Config()).merge(origin_config)
            except (KeyError, TypeError):
                pass
            try:
                cfg = (cfg or Config()).merge(o.cfg)
            except (AttributeError, TypeError):
                pass
            if cfg is not None:
                mem.append(o)
                refs.setdefault(id(o), path)
                return rec(cfg, path)
            try:
                return pydantic_core.to_jsonable_python(o)
            except Exception:
                raise TypeError(f"Cannot dump {o!r} at {join_path(path)}")

        return rec(self)

    def to_cfg_str(self):
        """
        Export a config to a string in the cfg format
        by serializing it first

        Returns
        -------
        str
        """
        additional_sections = {}

        prepared = flatten_sections(Config.serialize(self))
        prepared.update(flatten_sections(additional_sections))

        parser = ConfigParser(interpolation=None)
        parser.optionxform = str
        for section_name, section in prepared.items():
            parser.add_section(section_name)
            parser[section_name].update(
                {join_path((k,)): dumps(v) for k, v in section.items()}
            )
        s = StringIO()
        parser.write(s)
        return s.getvalue()

    def to_yaml_str(self):
        import yaml

        class ConfitYamlDumper(yaml.SafeDumper):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)

            def represent_ref(self, node):
                return super().represent_scalar("tag:yaml.org,2002:str", str(node))

            def represent_str(self, data):
                node = super().represent_scalar("tag:yaml.org,2002:str", data)
                if set(",'\"{}[]$\n\t") & set(data):
                    node.style = "'" if data.count('"') > data.count("'") else '"'
                return node

            yaml_representers = {
                **yaml.SafeDumper.yaml_representers,
                Config: yaml.SafeDumper.represent_dict,
                Reference: represent_ref,
                str: represent_str,
            }

        return yaml.dump(
            self.serialize(), Dumper=ConfitYamlDumper, sort_keys=False, indent=4
        )

    to_str = to_cfg_str

    def resolve(self, deep=True, registry: Any = None, root: Mapping = None) -> Any:
        """
        Resolves the parts of the nested config object with @ variables using
        a registry, and then interpolate references in the config.

        Parameters
        ----------
        deep: bool
            Should we resolve deeply
        registry:
            Registry to use when resolving
        root: Mapping
            The root of the config tree. Used for resolving references.

        Returns
        -------
        Union[Config, Any]
        """
        if root is None:
            root = self

        if registry is None:
            from .registry import get_default_registry

            registry = get_default_registry()
        resolved_locs = {}
        seen_locs = set()

        def resolve_reference(ref: Reference) -> Any:
            # Since a dotted name inside a string literal looks like a reference,
            # we also match whole string literals and leave them untouched
            pat = re.compile(rf"(?P<path>{PATH}:?)|{STRING}")

            def get_parts(match: re.Match):
                """
                Split a matched reference into the path parts used as keys of
                `local_names`, or return None when the match is a string literal,
                an attribute after `:` or a python keyword
                """
                path = match.group("path")
                if path is None:
                    return None
                start = match.start()
                if start > 0 and ref.value[start - 1] == ":":
                    return None
                parts = split_path(path.rstrip(":"))

                # Check if part is any special python keyword
                if len(parts) == 1 and parts[0] in keyword.kwlist:
                    return None
                return parts

            def replace(match: re.Match):
                parts = get_parts(match)
                if parts is None:
                    return match.group()
                path = match.group()
                try:
                    return local_names[parts] + ("." if path.endswith(":") else "")
                except KeyError:
                    raise KeyError(path)

            local_names = {}
            for match in pat.finditer(ref.value):
                parts = get_parts(match)
                if parts is not None:
                    local_names.setdefault(parts, f"var_{len(local_names)}")

            local_leaves = DynamicLocals(local_names, root, resolved_locs, rec)

            replaced = pat.sub(replace, ref.value)

            res = safe_eval(replaced, local_leaves)

            return res

        def rec(obj, loc: Tuple[Union[str, int]] = ()):
            """
            Parameters
            ----------
            obj: Any
                The current object being resolved
            loc: Sequence[str]
                Internal variable
                Current path in tree

            Returns
            -------

            """
            if id(obj) in resolved_locs:
                return resolved_locs[id(obj)]

            if id(obj) in seen_locs:
                raise CyclicReferenceError(tuple(loc))

            seen_locs.add(id(obj))

            if not deep and len(loc) > 1:
                return obj

            if isinstance(obj, Mapping):
                resolved = Config({k: rec(v, (*loc, k)) for k, v in obj.items()})

                registries = [
                    (key, value, getattr(registry, key[1:]))
                    for key, value in resolved.items()
                    if isinstance(key, str) and key.startswith("@")
                ]
                assert len(registries) <= 1, (
                    f"Cannot resolve using multiple registries at {'.'.join(loc)}"
                )

                if len(registries) == 1:
                    raw_key, value, registry_value = registries[0]
                    cfg = resolved
                    params = dict(resolved)
                    params.pop(raw_key)
                    value = value.strip()
                    is_draft = value.endswith("!draft")
                    if is_draft:
                        value = value[: -len("!draft")].strip()
                    fn = registry_value.get(value)
                    try:
                        if is_draft:
                            resolved = Draft(fn, params, loc)
                        else:
                            resolved = fn(**params)
                        # The `validate_arguments` decorator has most likely
                        # already put the resolved config in the registry
                        # but for components that are instantiated without it
                        # we need to do it here
                        Config._store_resolved(resolved, cfg)
                    except ConfitValidationError as e:
                        e = e.with_path(loc).with_traceback(
                            remove_lib_from_traceback(e.__traceback__)
                        )
                        if not is_debug():
                            e.__cause__ = None
                            e.__suppress_context__ = True
                        raise e

            elif isinstance(obj, list):
                resolved = [rec(v, (*loc, i)) for i, v in enumerate(obj)]
            elif isinstance(obj, tuple):
                resolved = tuple(rec(v, (*loc, i)) for i, v in enumerate(obj))
            elif isinstance(obj, Reference):
                while True:
                    try:
                        resolved = resolve_reference(obj)
                        break
                    except (KeyError, NameError):
                        raise MissingReference(obj)
            else:
                resolved = obj

            resolved_locs[id(obj)] = resolved

            return resolved

        return rec(self, ())

    def merge(
        self,
        *updates: Union[Dict[str, Any], "Config"],
        remove_extra: bool = False,
    ) -> "Config":
        """
        Deep merge two configs. Heavily inspired from `thinc`'s config merge function.

        Parameters
        ----------
        updates: Union[Config, Dict]
            Configs to update the original config
        remove_extra:
            If true, restricts update to keys that existed in the original config

        Returns
        -------
        The new config
        """

        def deep_set(current, path, val):
            if path not in current and remove_extra:
                return
            current[path] = val

        def rec(old, new):
            for key, new_val in list(new.items()):
                if "." in key:
                    deep_set(old, key, new_val)
                    continue

                if key not in old:
                    if remove_extra:
                        continue
                    else:
                        old[key] = new_val
                        continue

                old_val = old[key]
                if isinstance(old_val, dict) and isinstance(new_val, dict):
                    old_resolver = next(
                        (
                            k
                            for k in old_val
                            if isinstance(key, str) and k.startswith("@")
                        ),
                        None,
                    )
                    new_resolver = next(
                        (
                            k
                            for k in new_val
                            if isinstance(key, str) and k.startswith("@")
                        ),
                        None,
                    )
                    if (
                        new_resolver is not None
                        and old_resolver is not None
                        and (
                            old_resolver != new_resolver
                            or old_val.get(old_resolver) != new_val.get(new_resolver)
                        )
                    ):
                        old[key] = new_val
                    else:
                        rec(old[key], new_val)
                else:
                    old[key] = new_val
            return old

        config = self.copy()
        for u in updates:
            rec(config, u)
        return config

    def copy(self: T) -> T:
        """
        Deep copy of the config, but not of the underlying data.
        Should also work with other types of objects (e.g. lists, tuples, etc.)

        ```
        Config.copy([1, 2, {"ok": 3}}]) == [1, 2, {"ok": 3}]
        ```

        Returns
        -------
        Any
        """
        seen = {}

        def rec(obj):
            if id(obj) in seen:
                return seen[id(obj)]
            seen[id(obj)] = obj
            if isinstance(obj, (Config, dict)):
                return type(obj)(
                    {k: rec(v) for k, v in obj.items()},
                )
            elif isinstance(obj, list):
                return [rec(v) for v in obj]
            elif isinstance(obj, tuple):
                return tuple(rec(v) for v in obj)
            elif isinstance(obj, Reference):
                return Reference(obj.value)
            else:
                return obj

        copy = rec(self)
        return copy

    @classmethod
    def _store_resolved(
        cls,
        resolved: Any,
        config: Dict[str, Any],
        is_constructor: bool = False,
    ):
        """
        Adds a resolved object and its origin to the serialization mappings
        for later retrieval during serialization
        ([`.serialize`][confit.config.Config.serialize])

        Parameters
        ----------
        resolved: Any
        config: Config
        is_constructor: bool
            Whether the config comes from a call to the constructor of a class
        """
        try:
            RESOLVED_TO_CONFIG[resolved] = config
            origins = RESOLVED_TO_CONFIGS.setdefault(resolved, [])
            name = {k: v for k, v in config.items() if k.startswith("@")}
            if is_constructor:
                # Parent constructors called via super().__init__ are recorded before
                # this one, so we drop them
                origins.clear()
            elif name and origins and name.items() <= origins[-1].items():
                # Config.resolve records the same call again, so we only keep its
                # version, which has the params in the user's order
                origins.pop()
            origins.append(config)
        except TypeError:
            pass


def merge_from_disk(
    config_paths: Union[Path, List[Path]],
    returned_name: str = "first",
):
    """
    Merge multiple configs loaded from the filesystem
    and return the merged config as well as the name of the config

    Parameters
    ----------
    config_paths: Union[Path, List[Path]]
        Paths to the config files
    returned_name: str
        If "first", the name of the first config is returned as the name of the merged
        config. If "concat", the names of the configs are concatenated with a "+" sign

    Returns
    -------

    """
    assert returned_name in {"first", "concat"}
    if isinstance(config_paths, Path):
        config_paths = [config_paths]

    configs = [Config.from_disk(p, resolve=False) for p in config_paths]
    config_names = [p.stem for p in config_paths]

    name = config_names[0] if returned_name == "first" else "+".join(config_names)

    config = configs.pop(0)
    return config.merge(*configs), name
