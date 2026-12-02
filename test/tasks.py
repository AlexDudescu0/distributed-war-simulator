import logging
import requests
from celery import shared_task
from django.db import transaction

from .models import Person, Battle, BattleEvent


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

@shared_task(
    autoretry_for=(requests.exceptions.RequestException,),
    retry_backoff=True,
    retry_backoff_max=60,
    retry_kwargs={"max_retries": 5}
)
def fetch_fight_batch(base_url, batch_id=0):
    url = f"{base_url}/fight/{batch_id}"
    response = requests.get(url, timeout=20)
    response.raise_for_status()
    payload = response.json()

    records = payload.get("data", [])
    if records:
        for fight in records:
            simulate_fight_from_json.delay(fight)

    next_batch_id = payload.get("next_batch")
    if next_batch_id is not None and next_batch_id != "" and next_batch_id != -1:
        fetch_fight_batch.delay(base_url, next_batch_id)
    else:
        logger.info("Reached final fight batch at batch_id=%s. Payload keys: %s", batch_id, list(payload.keys()))

@shared_task
def simulate_fight_from_json(fight):
    blue_health = 100
    red_health = 100
    winner_id = None

    fight_steps = fight.get("steps", [])
    for step in fight_steps:
        if winner_id is None:
            if step["defender"] == fight["blue_soldier_id"]:
                blue_health -= step["damage"]
                if blue_health <= 0:
                    winner_id = fight["red_soldier_id"]
            else:
                red_health -= step["damage"]
                if red_health <= 0:
                    winner_id = fight["blue_soldier_id"]

    if winner_id is None:
        if blue_health > red_health:
            winner_id = fight["blue_soldier_id"]
        elif red_health > blue_health:
            winner_id = fight["red_soldier_id"]

    with transaction.atomic():
        battle, _ = Battle.objects.update_or_create(
            fight_id=fight["fight_id"],
            defaults={
                "blue_soldier_id": fight["blue_soldier_id"],
                "red_soldier_id": fight["red_soldier_id"],
                "winner_id": winner_id
            }
        )

        battle_event_objects = [
            BattleEvent(
                battle=battle,
                turn_index=turn_index,
                attacker_id=step["attacker"],
                defender_id=step["defender"],
                damage=step["damage"]
            )
            for turn_index, step in enumerate(fight_steps)
        ]

        BattleEvent.objects.bulk_create(battle_event_objects, ignore_conflicts=True)

    return winner_id

@shared_task
def simulate_fight_from_db(battle_id):
    battle = Battle.objects.get(pk=battle_id)
    events = battle.battle_events.all().order_by("turn_index")
    blue_health = 100
    red_health = 100
    winner_id = None

    for event in events:
        if winner_id is None:
            if event.defender_id == battle.blue_soldier_id:
                blue_health -= event.damage
                if blue_health <= 0:
                    winner_id = battle.red_soldier_id
                    break
            else:
                red_health -= event.damage
                if red_health <= 0:
                    winner_id = battle.blue_soldier_id
                    break

    if winner_id is None:
        if blue_health > red_health:
            winner_id = battle.blue_soldier_id
        elif red_health > blue_health:
            winner_id = battle.red_soldier_id

    battle.blue_soldier_health = blue_health
    battle.red_soldier_health = red_health
    battle.winner_id = winner_id
    battle.is_simulated = True
    battle.save(update_fields=["blue_soldier_health", "red_soldier_health", "winner_id", "is_simulated"])

    return winner_id


