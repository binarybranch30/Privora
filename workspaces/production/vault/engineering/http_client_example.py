"""Public example: calling our status API with retries. (Sample document for Privora Production.)"""
import time

import requests


def get_status(base_url: str, attempts: int = 3) -> dict:
    for attempt in range(1, attempts + 1):
        try:
            response = requests.get(f"{base_url}/status", timeout=5)
            response.raise_for_status()
            return response.json()
        except requests.RequestException:
            if attempt == attempts:
                raise
            time.sleep(2 ** attempt)
    return {}


if __name__ == "__main__":
    print(get_status("https://status.example.com"))
