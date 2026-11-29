"""Northstar SDK quickstart.

Run with:
    export NORTHSTAR_API_KEY=...   # create one in Settings -> API keys
    python quickstart.py
"""
from northstar_sdk.client import Client, NorthstarError


def main() -> None:
    with Client.from_env() as client:
        project = client.create_project("quickstart-demo", description="Created by the SDK quickstart")
        print(f"Created project {project['id']} ({project['name']})")

        print("Your projects:")
        for item in client.list_projects():
            print(f"  - {item['name']:<30} created {item['created_at']}")

        print("Recent events for the demo project:")
        count = 0
        for event in client.list_events(project["id"]):
            print(f"  {event['timestamp']}  {event['type']}")
            count += 1
            if count >= 10:
                break
        if count == 0:
            print("  (no events yet - try pushing a deployment)")


if __name__ == "__main__":
    try:
        main()
    except NorthstarError as error:
        print(f"Request failed: {error.message} (request id {error.request_id})")
        raise SystemExit(1)
