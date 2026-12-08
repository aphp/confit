import torch

from confit import Registry, validate_arguments


class registry:
    misc = Registry(("mytest", "misc"), entry_points=True)


@registry.misc.register("get_len")
def get_len(*, string: str) -> torch.Tensor:
    """
    Get length of a string.

    Parameters
    ----------
    string : str
        Input string.

    Returns
    -------
    torch.Tensor
        Length of the string.
    """
    return torch.tensor([len(string)])


@validate_arguments
def get_validated_len(*, string: str) -> torch.Tensor:
    return torch.tensor([len(string)])


@validate_arguments(registry=registry)
def get_validated_len_with_registry(*, string: str) -> torch.Tensor:
    return torch.tensor([len(string)])


draft_value = get_len.draft(string="ok")
value = draft_value.instantiate()
