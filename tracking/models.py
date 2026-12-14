from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from decimal import Decimal
from django.utils import timezone

class TennisFocus(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="tennis_focuses",
    )
    title = models.CharField(max_length=150)
    goal = models.TextField(blank=True)
    start_date = models.DateField()
    end_date = models.DateField(blank=True, null=True)
    target_sessions = models.PositiveIntegerField(
        blank=True,
        null=True,
        validators=[MinValueValidator(1)],
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-start_date", "-created_at"]
        verbose_name_plural = "tennis focuses"
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(end_date__isnull=True)
                    | models.Q(
                        end_date__gte=models.F("start_date")
                    )
                ),
                name="tennis_focus_valid_date_range",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(target_sessions__isnull=True)
                    | models.Q(target_sessions__gte=1)
                ),
                name="tennis_focus_positive_session_target",
            ),
        ]

    def clean(self):
        super().clean()

        if (
            self.start_date
            and self.end_date
            and self.end_date < self.start_date
        ):
            raise ValidationError({
                "end_date": "End date must be on or after the start date."
            })

    def __str__(self):
        return self.title

class TrackedSession(models.Model):
    class Status(models.TextChoices):
        IN_PROGRESS = "in_progress", "In progress"
        COMPLETED = "completed", "Completed"

    status = models.CharField(
        max_length=15,
        choices=Status.choices,
        default=Status.COMPLETED,
    )
    started_at = models.DateTimeField(
        blank=True,
        null=True,
    )
    finished_at = models.DateTimeField(
        blank=True,
        null=True,
    )

    class Meta:
        abstract = True
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(status="completed")
                    | models.Q(
                        status="in_progress",
                        started_at__isnull=False,
                        finished_at__isnull=True,
                    )
                ),
                name="%(app_label)s_%(class)s_valid_status",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(finished_at__isnull=True)
                    | models.Q(started_at__isnull=False)
                ),
                name="%(app_label)s_%(class)s_finish_requires_start",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(finished_at__isnull=True)
                    | models.Q(
                        finished_at__gte=models.F("started_at")
                    )
                ),
                name="%(app_label)s_%(class)s_valid_time_order",
            ),
        ]

    @property
    def is_in_progress(self):
        return self.status == self.Status.IN_PROGRESS

    @property
    def elapsed_seconds(self):
        if self.started_at is None:
            return None

        if self.is_in_progress:
            end = timezone.now()
        else:
            end = self.finished_at

        if end is None:
            return None

        return max(
            0,
            int((end - self.started_at).total_seconds()),
        )

    @property
    def duration_display(self):
        seconds = self.elapsed_seconds

        if seconds is None:
            return "Duration not recorded"

        hours, remainder = divmod(seconds, 3600)
        minutes, seconds = divmod(remainder, 60)

        if hours:
            return f"{hours} hr {minutes} min"

        return f"{minutes} min {seconds} sec"

class TennisSession(TrackedSession):
    class SessionType(models.TextChoices):
        LESSON = "lesson", "Group lesson"
        PRACTICE = "practice", "Practice"
        MATCH = "match", "Match"

    class MatchResult(models.TextChoices):
        WON = "won", "Won"
        LOST = "lost", "Lost"
        UNFINISHED = "unfinished", "Unfinished"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="tennis_sessions",
    )
    training_focus = models.ForeignKey(
        TennisFocus,
        on_delete=models.SET_NULL,
        related_name="sessions",
        blank=True,
        null=True,
    )
    date = models.DateField()
    start_time = models.TimeField(blank=True, null=True)
    session_type = models.CharField(
        max_length=10,
        choices=SessionType.choices,
    )
    focus = models.CharField(max_length=150)
    notes = models.TextField(blank=True)
    coach_feedback = models.TextField(blank=True)
    next_practice_goal = models.CharField(
        max_length=250,
        blank=True,
    )
    match_result = models.CharField(
        max_length=10,
        choices=MatchResult.choices,
        blank=True,
    )
    score = models.CharField(
        max_length=100,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date", "-start_time", "-created_at"]
        constraints = TrackedSession.Meta.constraints
    def clean(self):
        super().clean()

        if self.training_focus_id:
            if self.training_focus.user_id != self.user_id:
                raise ValidationError({
                    "training_focus": "Choose one of your own training focuses."
                })

    def __str__(self):
        return f"{self.get_session_type_display()} — {self.date}"


class MatchSet(models.Model):
    session = models.ForeignKey(
        TennisSession,
        on_delete=models.CASCADE,
        related_name="sets",
    )
    number = models.PositiveSmallIntegerField()
    my_games = models.PositiveSmallIntegerField()
    opponent_games = models.PositiveSmallIntegerField()
    my_tiebreak_points = models.PositiveSmallIntegerField(
        blank=True,
        null=True,
    )
    opponent_tiebreak_points = models.PositiveSmallIntegerField(
        blank=True,
        null=True,
    )

    class Meta:
        ordering = ["number"]
        constraints = [
            models.UniqueConstraint(
                fields=["session", "number"],
                name="unique_set_number_per_session",
            ),
            models.CheckConstraint(
                condition=models.Q(number__gte=1),
                name="match_set_number_at_least_one",
            ),
        ]

    def __str__(self):
        return (
            f"Set {self.number}: "
            f"{self.my_games}–{self.opponent_games}"
        )
class ExerciseTrackingMode(models.TextChoices):
    STRENGTH = "strength", "Reps and weight"
    DURATION = "duration", "Duration"
class ExerciseDefinition(models.Model):
    class ProgressionDirection(models.TextChoices):
        INCREASE = "increase", "Increase weight"
        DECREASE_ASSISTANCE = "decrease_assistance", "Decrease assistance"
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="exercise_definitions",
    )
    catalog_exercise = models.ForeignKey(
        "CatalogExercise",
        on_delete=models.SET_NULL,
        related_name="personal_exercises",
        blank=True,
        null=True,
    )
    name = models.CharField(max_length=150)
    tracking_mode = models.CharField(
        max_length=10,
        choices=ExerciseTrackingMode.choices,
        default=ExerciseTrackingMode.STRENGTH,
    )
    duration_only = models.BooleanField(
        default=False,
        help_text=(
            "Record duration without a set goal or working-set count. "
            "Applies to linked past and future workouts."
        ),
    )
    equipment = models.CharField(
        max_length=150,
        blank=True,
        help_text="Identify the machine or equipment when relevant.",
    )
    notes = models.TextField(blank=True)
    video_url = models.URLField(
        max_length=500,
        blank=True,
    )
    goal_weight_kg = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        blank=True,
        null=True,
        validators=[MinValueValidator(Decimal("0"))],
    )
    goal_reps = models.PositiveSmallIntegerField(
        blank=True,
        null=True,
        validators=[MinValueValidator(1)],
    )
    goal_weight_basis = models.CharField(
        max_length=10,
        choices=[
            ("", "Not specified"),
            ("total", "Total"),
            ("per_side", "Per side"),
            ("dumbbell", "Per dumbbell"),
        ],
        blank=True,
        default="",
    )
    weight_progression_direction = models.CharField(
        max_length=20,
        choices=ProgressionDirection.choices,
        default=ProgressionDirection.INCREASE,
    )
    weight_progression_enabled = models.BooleanField(
        default=True,
        help_text=(
            "Show a progression hint when your complete goal is met "
            "in three consecutive completed workouts."
        ),
    )

    class Meta:
        ordering = ["name", "equipment", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "name", "equipment"],
                name="unique_user_exercise_equipment",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(goal_weight_kg__isnull=True)
                    | models.Q(goal_weight_kg__gte=0)
                ),
                name="exercise_goal_nonnegative_weight",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(goal_reps__isnull=True)
                    | models.Q(goal_reps__gte=1)
                ),
                name="exercise_goal_positive_reps",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        goal_weight_kg__isnull=True,
                        goal_reps__isnull=True,
                    )
                    | models.Q(
                        goal_weight_kg__isnull=False,
                        goal_reps__isnull=False,
                    )
                ),
                name="exercise_goal_requires_weight_and_reps",
            ),
        ]

    def clean(self):
        super().clean()

        errors = {}

        if (
            self.duration_only
            and self.tracking_mode != ExerciseTrackingMode.DURATION
        ):
            errors["duration_only"] = (
                "Choose duration logging for this option."
            )

        if (self.goal_weight_kg is None) != (self.goal_reps is None):
            errors["goal_reps"] = (
                "For a goal, enter both weight and reps, "
                "or leave both blank."
            )
        if (
            self.weight_progression_direction
            == self.ProgressionDirection.DECREASE_ASSISTANCE
            and self.tracking_mode != ExerciseTrackingMode.STRENGTH
        ):
            errors["weight_progression_direction"] = (
                "Assistance progression requires strength logging."
            )
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        if self.equipment:
            return f"{self.name} — {self.equipment}"
        return self.name

class GymWorkout(TrackedSession):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="gym_workouts",
    )
    source_template = models.ForeignKey(
        "WorkoutTemplate",
        on_delete=models.SET_NULL,
        related_name="logged_workouts",
        blank=True,
        null=True,
    )
    date = models.DateField()
    start_time = models.TimeField(blank=True, null=True)
    title = models.CharField(max_length=150)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date", "-start_time", "-created_at"]
        constraints = TrackedSession.Meta.constraints
    def __str__(self):
        return f"{self.title} — {self.date}"


class GymExercise(models.Model):
    class Inclusion(models.TextChoices):
        INCLUDED = "included", "Included"
        OMITTED = "omitted", "Not doing today"
        SKIPPED = "skipped", "Skipped"

    inclusion = models.CharField(
        max_length=10,
        choices=Inclusion.choices,
        default=Inclusion.INCLUDED,
    )
    copied_from_template = models.BooleanField(default=False)
    notes = models.TextField(blank=True)
    workout = models.ForeignKey(
        GymWorkout,
        on_delete=models.CASCADE,
        related_name="exercises",
    )
    definition = models.ForeignKey(
        ExerciseDefinition,
        on_delete=models.PROTECT,
        related_name="workout_entries",
        blank=True,
        null=True,
    )
    name = models.CharField(max_length=150)
    tracking_mode = models.CharField(
        max_length=10,
        choices=ExerciseTrackingMode.choices,
        default=ExerciseTrackingMode.STRENGTH,
    )
    position = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1)],
    )
    planned_sets = models.PositiveSmallIntegerField(
        default=3,
        validators=[MinValueValidator(1)],
    )
    class Meta:
        ordering = ["position", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["workout", "position"],
                name="unique_gym_exercise_position",
            ),
            models.CheckConstraint(
                condition=models.Q(position__gte=1),
                name="gym_exercise_positive_position",
            ),
        ]

    def clean(self):
        super().clean()

        if self.definition_id and self.workout_id:
            if self.definition.user_id != self.workout.user_id:
                raise ValidationError({
                    "definition": "Choose an exercise from your own library."
                })

    @property
    def is_duration_only(self):
        return (
            self.tracking_mode == ExerciseTrackingMode.DURATION
            and self.definition_id is not None
            and self.definition.duration_only
        )

    @property
    def recorded_duration_display(self):
        total = sum(
            entry.duration_seconds or 0
            for entry in self.sets.all()
        )
        minutes, seconds = divmod(total, 60)

        if minutes and seconds:
            return f"{minutes} min {seconds} sec"
        if minutes:
            return f"{minutes} min"
        return f"{seconds} sec"
    def __str__(self):
        return self.name


class GymSet(models.Model):
    class SetType(models.TextChoices):
        WORKING = "working", "Working set"
        WARMUP = "warmup", "Warm-up"

    set_type = models.CharField(
        max_length=10,
        choices=SetType.choices,
        default=SetType.WORKING,
    )
    class WeightBasis(models.TextChoices):
        UNSPECIFIED = "", "Not specified"
        TOTAL = "total", "Total"
        PER_SIDE = "per_side", "Per side"
        PER_DUMBBELL = "dumbbell", "Per dumbbell"

    weight_basis = models.CharField(
        max_length=10,
        choices=WeightBasis.choices,
        blank=True,
        default=WeightBasis.UNSPECIFIED,
    )
    exercise = models.ForeignKey(
        GymExercise,
        on_delete=models.CASCADE,
        related_name="sets",
    )
    number = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1)],
    )
    reps = models.PositiveSmallIntegerField(
        blank=True,
        null=True,
        validators=[MinValueValidator(1)],
    )
    weight_kg = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        blank=True,
        null=True,
        validators=[MinValueValidator(Decimal("0"))],
        help_text="External weight in kg. Use 0 for bodyweight only.",
    )
    duration_seconds = models.PositiveIntegerField(
        blank=True,
        null=True,
        validators=[MinValueValidator(1)],
    )

    class Meta:
        ordering = ["number"]
        constraints = [
            models.UniqueConstraint(
                fields=["exercise", "number"],
                name="unique_gym_set_number",
            ),
            models.CheckConstraint(
                condition=models.Q(number__gte=1),
                name="gym_set_positive_number",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(reps__isnull=True)
                    | models.Q(reps__gte=1)
                ),
                name="gym_set_positive_reps",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(weight_kg__isnull=True)
                    | models.Q(weight_kg__gte=0)
                ),
                name="gym_set_nonnegative_weight",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(duration_seconds__isnull=True)
                    | models.Q(duration_seconds__gte=1)
                ),
                name="gym_set_positive_duration",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        reps__isnull=False,
                        weight_kg__isnull=False,
                        duration_seconds__isnull=True,
                    )
                    | models.Q(
                        reps__isnull=True,
                        weight_kg__isnull=True,
                        duration_seconds__isnull=False,
                    )
                ),
                name="gym_set_strength_or_duration",
            ),
        ]

    def clean(self):
        super().clean()

        if not self.exercise_id:
            return

        if self.exercise.tracking_mode == ExerciseTrackingMode.DURATION:
            if self.duration_seconds is None:
                raise ValidationError(
                    "Enter a duration for this activity."
                )

            if self.reps is not None or self.weight_kg is not None:
                raise ValidationError(
                    "Timed activities use duration, not reps or weight."
                )
        else:
            if self.reps is None or self.weight_kg is None:
                raise ValidationError(
                    "Enter both reps and weight."
                )

            if self.duration_seconds is not None:
                raise ValidationError(
                    "Strength exercises use reps and weight, not duration."
                )

    @property
    def duration_display(self):
        if self.duration_seconds is None:
            return ""

        minutes, seconds = divmod(self.duration_seconds, 60)

        if minutes and seconds:
            return f"{minutes} min {seconds} sec"
        if minutes:
            return f"{minutes} min"
        return f"{seconds} sec"
    @property
    def weight_display(self):
        if self.weight_kg is None:
            return ""

        if self.weight_kg == 0:
            return "Bodyweight"

        labels = {
            self.WeightBasis.TOTAL: "total",
            self.WeightBasis.PER_SIDE: "per side",
            self.WeightBasis.PER_DUMBBELL: "per dumbbell",
        }
        label = labels.get(
            self.weight_basis,
            "basis not recorded",
        )

        return f"{self.weight_kg} kg ({label})"

    @property
    def performance_display(self):
        if self.duration_seconds is not None:
            return self.duration_display

        if self.weight_kg == 0:
            return f"{self.reps} reps · Bodyweight"

        return f"{self.reps} reps × {self.weight_display}"
    def __str__(self):
        if self.duration_seconds is not None:
            return f"Set {self.number}: {self.duration_display}"

        return (
            f"Set {self.number}: "
            f"{self.reps} reps × {self.weight_kg} kg"
        )

class BodyMeasurement(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="body_measurements",
    )
    date = models.DateField()
    weight_kg = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        blank=True,
        null=True,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    waist_cm = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        blank=True,
        null=True,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date", "-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(weight_kg__isnull=False)
                    | models.Q(waist_cm__isnull=False)
                ),
                name="body_measurement_requires_value",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(weight_kg__isnull=True)
                    | models.Q(weight_kg__gt=0)
                ),
                name="body_measurement_positive_weight",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(waist_cm__isnull=True)
                    | models.Q(waist_cm__gt=0)
                ),
                name="body_measurement_positive_waist",
            ),
        ]

    def clean(self):
        super().clean()

        if self.weight_kg is None and self.waist_cm is None:
            raise ValidationError(
                "Enter bodyweight, waist measurement, or both."
            )

    def __str__(self):
        return f"Body measurements — {self.date}"

class WorkoutRoutine(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="workout_routines",
    )
    name = models.CharField(max_length=150)
    sessions_per_week = models.PositiveSmallIntegerField(
        default=3,
        validators=[
            MinValueValidator(1),
            MaxValueValidator(7),
        ],
    )
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["name", "pk"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(sessions_per_week__range=(1, 7)),
                name="routine_sessions_between_one_and_seven",
            ),
        ]

    def __str__(self):
        return self.name


class WorkoutTemplate(models.Model):
    routine = models.ForeignKey(
        WorkoutRoutine,
        on_delete=models.CASCADE,
        related_name="templates",
    )
    name = models.CharField(
        max_length=150,
        help_text="For example: FBW A or FBW B.",
    )
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["name", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["routine", "name"],
                name="unique_workout_template_in_routine",
            ),
        ]

    def __str__(self):
        return self.name


class TemplateExercise(models.Model):
    template = models.ForeignKey(
        WorkoutTemplate,
        on_delete=models.CASCADE,
        related_name="exercises",
    )
    definition = models.ForeignKey(
        ExerciseDefinition,
        on_delete=models.PROTECT,
        related_name="template_entries",
    )
    position = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1)],
    )
    planned_sets = models.PositiveSmallIntegerField(
        default=3,
        validators=[MinValueValidator(1)],
    )
    target_reps = models.PositiveSmallIntegerField(
        blank=True,
        null=True,
        validators=[MinValueValidator(1)],
    )
    target_duration_seconds = models.PositiveIntegerField(
        blank=True,
        null=True,
        validators=[MinValueValidator(1)],
    )

    class Meta:
        ordering = ["position", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["template", "position"],
                name="unique_template_exercise_position",
            ),
            models.CheckConstraint(
                condition=models.Q(position__gte=1),
                name="template_exercise_positive_position",
            ),
            models.CheckConstraint(
                condition=models.Q(planned_sets__gte=1),
                name="template_exercise_positive_sets",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(target_reps__isnull=True)
                    | models.Q(target_reps__gte=1)
                ),
                name="template_exercise_positive_reps",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(target_duration_seconds__isnull=True)
                    | models.Q(target_duration_seconds__gte=1)
                ),
                name="template_exercise_positive_duration",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(target_reps__isnull=True)
                    | models.Q(target_duration_seconds__isnull=True)
                ),
                name="template_exercise_one_target_type",
            ),
        ]

    def clean(self):
        super().clean()

        if self.definition_id and self.template_id:
            if self.definition.user_id != self.template.routine.user_id:
                raise ValidationError({
                    "definition": "Choose an exercise from your own library."
                })

            if self.definition.tracking_mode == ExerciseTrackingMode.DURATION:
                if self.target_reps is not None:
                    raise ValidationError({
                        "target_reps": "Duration exercises do not use target reps."
                    })
            elif self.target_duration_seconds is not None:
                raise ValidationError({
                    "target_duration_seconds":
                        "Strength exercises use target reps instead."
                })

    @property
    def target_duration_display(self):
        if self.target_duration_seconds is None:
            return ""

        minutes, seconds = divmod(self.target_duration_seconds, 60)

        if minutes and seconds:
            return f"{minutes} min {seconds} sec"
        if minutes:
            return f"{minutes} min"
        return f"{seconds} sec"

    def __str__(self):
        return f"{self.template}: {self.definition}"

class CatalogExercise(models.Model):
    source_id = models.CharField(max_length=200, unique=True)
    name = models.CharField(max_length=200)
    equipment = models.CharField(max_length=100, blank=True)
    category = models.CharField(max_length=100)
    level = models.CharField(max_length=50)
    primary_muscles = models.JSONField(default=list, blank=True)
    secondary_muscles = models.JSONField(default=list, blank=True)
    instructions = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["name", "source_id"]

    def __str__(self):
        return self.name

class OfflineOperation(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="offline_operations",
    )
    operation_id = models.UUIDField()
    request_hash = models.CharField(max_length=64)
    response = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user", "operation_id"],
                name="unique_user_offline_operation",
            ),
        ]