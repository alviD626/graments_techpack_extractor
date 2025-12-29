def get_filename_without_extension(name: str) -> str:
    """
    "abc.pdf" -> "abc"
    "abc.def.pdf" -> "abc.def"
    """
    return name.rsplit(".", 1)[0]