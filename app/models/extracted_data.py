class ExtractedData:
    """
    Simple wrapper if you want to pass around extraced JSON as a object. Currently not required for FastAPI, but kept for future use.
    """

    def __init__(self, json_data: dict):
        self.data = json_data
