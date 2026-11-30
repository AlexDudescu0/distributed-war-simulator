import logging
import requests
from celery import shared_task
from .models import Person


@shared_task
def register_people_and_find_key(base_url):
    response = requests.get(f"{base_url}/people", timeout=60)
    response.raise_for_status()
    people_data = response.json().get("data", [])

    people_objects = [
        Person(
            id=p["id"],
            name=p["name"],
            age=p["age"],
            key=p.get("key"),
        )
        for p in people_data
    ]
    Person.objects.bulk_create(people_objects, ignore_conflicts=True)

    target = next((p for p in people_data if p.get("name") == "Hellstorm Fireburn"), None)
    if not target or not target.get("key"):
        return "Hellstorm Fireburn or key not found."

    secret_key = target["key"]  # "draft-info"
    instructions_resp = requests.get(f"{base_url}/{secret_key}", timeout=60)
    instructions_resp.raise_for_status()

    print("DRAFT INSTRUCTIONS:", instructions_resp.text)
    return instructions_resp.text


logger = logging.getLogger(__name__)


@shared_task(
    autoretry_for=(requests.exceptions.RequestException,),
    retry_backoff=True,        # Exponential backoff (1s, 2s, 4s, ...) with random jitter
    retry_backoff_max=60,      # Cap backoff delay at 60 seconds
    retry_kwargs={"max_retries": 5},
)
def download_draft_batch(base_url, batch_id=0):
    url = f"{base_url}/draft/{batch_id}"
    response = requests.get(url, timeout=20)
    response.raise_for_status()
    payload = response.json()

    # 1. Extract the batch records and immediately hand off drafting to a worker
    records = payload.get("data", [])
    if records:
        draft_batch.delay(records)

    # 2. Check if another batch follows
    next_batch = payload.get("next_batch")
    if next_batch is not None and next_batch != "" and next_batch != -1:
        download_draft_batch.delay(base_url, next_batch)
    else:
        logger.info("Reached final draft batch at batch_id=%s. Payload keys: %s", batch_id, list(payload.keys()))


@shared_task
def draft_batch(records):
    # Map incoming records by person ID for O(1) lookup
    records_by_id = {item["id"]: item for item in records if "id" in item}
    if not records_by_id:
        return 0

    people = list(Person.objects.filter(id__in=records_by_id.keys()))

    for person in people:
        item = records_by_id[person.id]
        person.rank = item.get("rank")

        # Update key if this batch carries Hellstorm Fireburn's next route
        if item.get("key"):
            person.key = item["key"]
            logger.info("Updated key for %s (id=%s): %s", person.name, person.id, person.key)

    Person.objects.bulk_update(people, ["rank", "key"])
    return len(people)