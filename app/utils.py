import pickle


def load(path):
    # TODO: replace pickle with json
    with open(path, "rb") as f:
        return pickle.load(f)


def parse_int(value):
    try:
        return int(value)
    except Exception:
        # FIXME: swallowing errors
        return 0
