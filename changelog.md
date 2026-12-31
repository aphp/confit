# Changelog

## v0.13.2.dev0 (2026-12-31)

- Keep the `--` inside override values, eg `--command='["run.sh", "--seed=1"]'` used to give `["run.sh", "seed=1"]`
- Allow overriding a section with a dash in its name, eg `--prepare-data.output_dir=x`
- Exit with code 0 when a command returns a value, since `Cli.__call__` now returns None (`Cli.main` still returns the value)
- Read quoted YAML strings as standard YAML, eg `"\n"` is a newline and `'\n'` a backslash and a `n`
- With `__confit_serialization_origin__ = "first"`, an object whose class inherits from another registered class is now saved as its own class. Before, it was saved as the parent, eg edsnlp's `eds.extractive_qa` became an `eds.ner_crf` without its `questions`, because confit mistook the `super().__init__(...)` call for the user's call
- With `__confit_serialization_origin__ = "first"`, an object built from a config is now saved with its params in the order of this config, while they used to follow the order of the constructor's signature

## v0.13.1 (2026-12-08)

- IDEs and tools that use jedi now see the return type of a function decorated with `@validate_arguments`, e.g. completion works after `edsnlp.data.from_iterable(...).` and mkdocs-eds links the methods called on its result. Before, they found nothing after such a call, because `validate_arguments` gave the two type parameters of `Draftable` in the wrong order.

## v0.13.0 (2026-11-09)

- Keep string literals intact inside `${...}` references, so `${a.b + "/x.y"}` no longer turns `x.y` into a placeholder name
- Make the deprecated `raw_errors` details hashable, so EDS-PDF 0.10 shows pipeline config errors again instead of failing with `TypeError: unhashable type: 'dict'`
- Save a config whose list holds the same object twice so that it loads again, by writing the second item as a copy and references to list items from other keys as `${a.b[0]}` instead of `${a.b.0}`
- Accept registered classes that keep `object.__init__`, which used to fail with `SignatureError`, and reject their unexpected arguments with a validation error

## v0.13.0.dev1 (2026-09-09)

- Support validated functions created with exec without a module name
- Keep TypeError from legacy custom validators wrapped as validation errors

## v0.13.0.dev0 (2026-09-09)

- Fix nested validation error paths on Python 3.14
- Move to Pydantic v2, requiring version 2.1.1 or later
- Remove Pydantic v1 internals and wrapper attributes `.model`, `.vd` and `.validate`, keeping deprecated entry points needed by existing EDS-NLP clients
- Support parameter names such as `schema` without conflicts with model methods, using `validate_call` under the hood

## v0.12.0 (2026-08-11)

- Restore nested CLI applications with `Cli.add_subcommands()`. Confit CLI objects
  can temporarily still be mounted under Typer applications without making Typer
  a Confit dependency. `Cli.add_typer()` and Typer mounting now emit a visible
  deprecation warning and will be removed in the next major release.
- When a class instantiation is recorded by multiple factories (e.g. edsnlp's `load_pipe` which in turns calls the pipe architecture factory), we don't overwrite the instance origin and instead make it accessible to the config serializer via `__confit_serialization_origin__ = 'first'|'last'` on registered objects to decide which factory config to use when serializing the object.

## v0.11.1 (2026-06-15)

- Fix package source discovery

## v0.11.0 (2026-06-15)

- Fix indexing: `Config.from_yaml_str(...)[key]` is now a Config object if it's a mapping
- Drop typer and click, and handle the CLI ourselves, with better rendering for complex functions
- Fix, correctly locate param error in error log when using Draft objects
- Don't fail but warn, when we suspect that un unquoted string might actually be an object in config files.
- Improved typing checks for drafts: we forbid string type hints, as we cannot validate against them

## v0.10.2 (2025-12-11)

- Confit should not complain anymore when given multiline strings

## v0.10.1 (2025-09-29)

- Simplify typing of `Registry.register(...)` to help jedi infer the type of the registered callable

## v0.10.0 (2025-08-26)

- Drop `auto_draft_in_config`, in favor of explicitly using
  ```
  @registry: myname !draft
  ```
  to define a draft object
- :boom: Even if a `MyClass.draft(...)` instantiation contains all required parameter, it will now still return a draft. `draft.instantiate` must be called to instantiate the actual object.
- Support `isinstance(obj, Draft)` for Draft instances

## v0.9.0 (2025-05-15)

- Fix calling @validate_arguments on classes with wrapped `__init__` functions (e.g. accelerate loggers)
- Enforce `auto_draft_in_config` parameter when a function is imported via entry points (i.e., apply precedence to function passed to `Registry.register`, instead of the one got from the entry point)
- Add `default_config` option in CLI decorator

## v0.8.0 (2025-04-15)

- Added `auto_draft_in_config` parameter to `register(...)` function. This is meant for functions that can only be partially be instantiated by a user, because a required parameter will be provided by the library later.

  For instance:

  - EDS-NLP's `ScheduledOptimizer` requires the pipeline parameters, which depends on the pipeline being trained
  - EDS-NLP's local trackers (like `csv` and `json`) require `logging_dir` which might be defined in the `edsnlp.train` function.

  If a callable registered with `auto_draft_in_config=True` is resolved with missing required parameters, a `Draft[ReturnType]` class is returned.
  This class can then be instantiated via the draft.instantiate method.
  We don't instantiate a Draft class via the `__call__` method to avoid users mistakenly proceeding with a non instantiated class.
  Instead, whenever a Draft an attribute or a method is requested on Draft class, outside the Draft few specific attrs/methods,
  a message error is displayed explaining how this object is not instantiated yet.

  The user can also explicitly instantiate the Draft object via the `Class.draft` method for classes that have been wrapped with `validate_arguments`.

- Added a `Validatable` class that can be inherited from to run a `validate` class method whenever the class is validated


## v0.7.5 (2025-03-21)

- Allow non-string keys in config files

## v0.7.4 (2025-01-15)

- Allow larger than 4096 bytes config files
- Escape tabs and newline when serializing to a config file
- Fix an infinite loop that occurred when resolving a reference to a field with a null value

## v0.7.3 (2024-12-11)

- Support interpolated seed in the config file (as a reminder, the seed is treated specifically by confit to initialize random generators **before** any object is resolved)
- Support if/else expressions in interpolation, and only resolve the relevant branch

## v0.7.2 (2024-11-23)

- Seed the program *BEFORE* the config file is resolved and components have been instantiated, to ensure reproducibility.

## v0.7.1 (2024-11-21)

- Force utf-8 encoding when writing a config file (ini or yaml)

## v0.7.0 (2024-10-22)

### Changed

- Aborting a script will now show the traceback

### Fixed

- Confit should no longer cause pydantic v1 deprecation warnings

## v0.6.0 (2024-09-13)

### Fixed

- Support IPython autoreload on confit wrapped functions
- Support using config files with scripts without a dedicated section header
- Disable configparser interpolation (% symbol)
- Better support for escaped strings in config files
- Various registry-related fixes

### Added

- Non-relevant fields (outside the script dedicated section) are no longer instantiated when running a script with a config file
- We now support loading and serializing configs in yaml syntax (`Confit.from_yaml_str`, `Confit.to_yaml_str`, `Confit.from_disk("___.yaml")` and `Confit.to_disk("___.yaml")`)

## v0.5.5

### Added

- Support fixing the path of validation errors raised inside a "validate" function (see the `AsList` meta type in the tests)

## v0.5.4

### Fixed

- We now forward function signature when accessing a callable via a deprecated registry name.
  This is useful when registry.get("deprecated-name") is inspected.

## v0.5.3

### Changed

- We now raise an error if a value in the config cannot be deserialized as a JSON object but contains characters that hint at a JSON object (e.g. quotes, brackets, etc.). This changes the old behavior where we would silently ignore the value and keep the string as is.

### Fixed

- Allow complex interpolations like `${[*section."key.with.dot", "baz"]}`

## v0.5.2

### Changed

- Keys with dots (or path-like keys in general) will be escaped when serializing a config
```python
{"section": {"deep.key": "ok"}}
```
will be serialized as
```ini
[section]
'deep.key' = "ok"
```

## v0.5.1

### Added

- Use context instead of func for set_seed to allow
  ```python
  with set_seed(42):
      # do stuff
      num = random.randint(0, 100)
  ```
- Add auto-reload plugin to work with confit wrapped functions in notebooks

## v0.5.0

### Added

- `deprecated` parameter to register an object under multiple names with deprecation warnings

### Fixed

- Stop interpreting type errors as validation errors when executing a validated function

## v0.4.3 - 31-08-2023

### Fixed

- Save var kwargs as separate fields

## v0.4.2 - 31-08-2023

### Fixed

- Re-enable extra/duplicate arg errors and uniformize between pydantic v1/v2
- Add pydantic-core dependency for jsonable types during dump

## v0.4.1 - 29-08-2023

### Fixed

- Use pydantic v2 context error only if it is an exception

## v0.4.0 - 29-08-2023

### Added

- Improve validation errors merging and display. By default, confit related frames and exception causes
  in the traceback are hidden.
- Show inner-confit traceback and exception chains if `CONFIT_DEBUG` env var is true
- Support for both Pydantic v2 and v1

### Fixed

- If the `seed` is given a default value in CLI, it can now be used by confit when no seed is given

## v0.3.0 - 25-08-2023

- Allow keyword only parameters
- Avoid import of all entry points by catalogue during failed registry lookup
- Fix bug in serialization, leading to mixed config fields

## v0.2.1 - 11-05-2023

- Fix un-allowed kwargs: accepted signatures are `fn(paramA, paramB=..., ... **kwargs)`


## v0.2.0 - 05-04-2023

- `Config.merge(...)` now only copies collections (not the underlying data) and doesn't split keys around dots
- `__path__` option has been removed (having a override_structure in .to_str() would be better)
- Allow to skip some parameters when storing config before resolution
- Allow to resolve only a part of a configuration
- Improve serialization (can refer to dict/tuple/list objects now) and merge the instance's `.cfg` attribute (which can be updated by the instance) with the stored config
- Add the `invoker` option to `.register(...)` to modify the arguments of the call to the registered function or do something with the result
- User defined `class registry` should now inherit from `RegistryCollection`

## v0.1.5 - 02-03-2023

- Verify the signature when registering rather than during a call
- Allow `**kwargs`

## v0.1.4 - 27-02-2023

- More robust resolution algorithm
- Cyclic reference detection
- Extended JSON syntax reading & writing (tuple & nested refs)
- Fix lists and tuple parsing
- Fix multi registration
- Fix inheritance between registered classes
- Multilingual doc & improved docs style

## v0.1.1 - 06-01-2023

### Features

- Enhanced references capabilities

## v0.1.0 - 30-12-2022

Inception ! :tada:

### Features

- Config object with pre-resolve
- typer CLI wrappers
- catalogue registries
- ...
