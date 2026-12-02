from django.db import models
from django.core.validators import MinValueValidator, MaxValueValidator

class Unit(models.Model):
    TYPE_CHOICES = [
        ('Infantry', 'Infantry'),
        ('Cannon', 'Cannon'),
        ('Cavalry', 'Cavalry'),
        ('Knight', 'Knight'),
    ]

    TEAM_CHOICES = [
        ('Blue', 'Blue'),
        ('Red', 'Red'),
    ]

    name = models.CharField(max_length=100)
    unit_type = models.CharField(max_length=20, choices=TYPE_CHOICES)
    team = models.CharField(max_length=10, choices=TEAM_CHOICES)
    health = models.IntegerField(
        default=100,
        validators=[MinValueValidator(0), MaxValueValidator(100)]
    )
    attack_points = models.IntegerField(
        validators=[MinValueValidator(0), MaxValueValidator(50)]
    )
    profile_image_link = models.URLField()

    def __str__(self):
        return f"{self.name} ({self.team} - {self.unit_type})"

class Fight(models.Model):
    fighter1 = models.ForeignKey(Unit, related_name='fights_as_fighter1', on_delete=models.CASCADE)
    fighter2 = models.ForeignKey(Unit, related_name='fights_as_fighter2', on_delete=models.CASCADE)
    winner = models.ForeignKey(Unit, related_name='fights_won', on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        winner_name = self.winner.name if self.winner else "Draw/Ongoing"
        return f"Fight #{self.id}: {self.fighter1.name} vs {self.fighter2.name} (Winner: {winner_name})"

class FightHistory(models.Model):
    fight = models.ForeignKey(Fight, related_name='history_steps', on_delete=models.CASCADE)
    step_number = models.IntegerField()
    attacker = models.ForeignKey(Unit, related_name='attacks_made', on_delete=models.CASCADE)
    defender = models.ForeignKey(Unit, related_name='attacks_received', on_delete=models.CASCADE)
    damage_dealt = models.IntegerField()
    attacker_health_after = models.IntegerField()
    defender_health_after = models.IntegerField()

    class Meta:
        ordering = ['step_number']

    def __str__(self):
        return f"Step {self.step_number}: {self.attacker.name} hits {self.defender.name} for {self.damage_dealt} damage"

class Person(models.Model):
    id = models.IntegerField(primary_key=True)
    name = models.CharField(max_length=100)
    age = models.IntegerField()
    key = models.CharField(max_length=100, null=True, blank=True)
    rank = models.CharField(max_length=100, null=True, blank=True)

    def __str__(self):
        return f"{self.name} (Age {self.age})"

class Battle(models.Model):
    fight_id = models.IntegerField(unique=True)
    blue_soldier = models.ForeignKey(Person, related_name='blue_soldier_battles', on_delete=models.CASCADE)
    red_soldier = models.ForeignKey(Person, related_name='red_soldier_battles', on_delete=models.CASCADE)
    winner = models.ForeignKey(Person, related_name='won_battles', on_delete=models.SET_NULL, null=True, blank=True)
    blue_soldier_health = models.IntegerField(default=100)
    red_soldier_health = models.IntegerField(default=100)
    is_simulated = models.BooleanField(default=False)

class BattleEvent(models.Model):
    battle = models.ForeignKey(Battle, related_name='battle_events', on_delete=models.CASCADE)
    turn_index = models.IntegerField()
    attacker = models.ForeignKey(Person, related_name='attacker_events', on_delete=models.CASCADE)
    defender = models.ForeignKey(Person, related_name='defender_events', on_delete=models.CASCADE)
    damage = models.IntegerField()

    class Meta:
        ordering = ['turn_index']
        constraints = [
            models.UniqueConstraint(fields=['battle', 'turn_index'], name='unique_battle_turn')
        ]