class RecordId:
    """A database id: 1 to 2147483647. Anything else is 'page not found' instead of a database error."""
    regex = r"[1-9][0-9]{0,9}"

    def to_python(self, value):
        number = int(value)
        if number > 2147483647:
            raise ValueError("too large")
        return number

    def to_url(self, value):
        return str(value)
