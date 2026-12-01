import os

COLLEGE_CONFIGS = {
    "hunter": {
        "college_key": "hunter",
        "college_name": "Hunter College",
        "seed_account": "hunterusg",
        # Used to tell rooms apart when matching events ("HW 416" vs "HN 416").
        "buildings": {
            "west": ["hunter west", "west building", "hw", "west"],
            "north": ["hunter north", "north building", "hn", "north"],
            "east": ["hunter east", "east building", "he", "east"],
            "thomas": ["thomas hunter", "th"],
        },
        # Ways students write the campus itself. A location of just "Hunter" says nothing.
        "campus_names": ["hunter", "hunter college", "cuny hunter"],
    },
}


def get_college_config(college_key: str | None = None):
    key = (college_key or os.getenv("COLLEGE_KEY") or "hunter").lower()
    config = COLLEGE_CONFIGS.get(key)
    if config is None:
        raise ValueError(f"Unsupported college key: {key!r}.")
    return config
