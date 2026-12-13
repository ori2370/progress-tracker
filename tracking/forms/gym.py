from django import forms
from django.utils import timezone
import re
from urllib.parse import parse_qs, urlsplit
from ..models import BodyMeasurement, GymWorkout,ExerciseDefinition,GymSet,GymExercise,ExerciseTrackingMode
from .session_timing import SessionTimingFormMixin
class BodyMeasurementForm(forms.ModelForm):
    class Meta:
        model = BodyMeasurement
        fields = ["date", "weight_kg", "waist_cm"]
        labels = {
            "weight_kg": "Bodyweight (kg)",
            "waist_cm": "Waist circumference (cm)",
        }
        widgets = {
            "date": forms.DateInput(attrs={"type": "date"}),
            "weight_kg": forms.NumberInput(
                attrs={"min": "0.01", "step": "0.01"}
            ),
            "waist_cm": forms.NumberInput(
                attrs={"min": "0.01", "step": "0.01"}
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        if not self.is_bound and not self.instance.pk:
            self.initial.setdefault("date", timezone.localdate())

class GymWorkoutForm(SessionTimingFormMixin, forms.ModelForm):
    class Meta:
        model = GymWorkout
        fields = ["date", "start_time", "title", "notes"]
        labels = {
            "title": "Workout name",
        }
        widgets = {
            "date": forms.DateInput(attrs={"type": "date"}),
            "start_time": forms.TimeInput(
                format="%H:%M",
                attrs={"type": "time"},
            ),
            "notes": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        if not self.is_bound and not self.instance.pk:
            self.initial.setdefault("date", timezone.localdate())

class ExerciseDefinitionForm(forms.ModelForm):
    class Meta:
        model = ExerciseDefinition
        fields = [
            "name",
            "tracking_mode",
            "duration_only",
            "equipment",
            "notes",
            "video_url",
            "goal_weight_kg",
            "goal_weight_basis",
            "goal_reps",
            "weight_progression_direction",
            "weight_progression_enabled",
        ]
        labels = {
            "name": "Exercise name",
            "tracking_mode": "Log using",
            "duration_only": "Duration only - no set goal",
            "equipment": "Equipment / machine",
            "video_url": "YouTube demonstration",
            "goal_weight_kg": "Goal weight (kg)",
            "goal_weight_basis": "Goal weight basis",
            "goal_reps": "Goal reps",
            "weight_progression_direction": "Progression direction",
            "weight_progression_enabled": "Allow automatic progression hints",
        }
        help_texts = {
            "equipment": "Useful for distinguishing different machines.",
            "goal_weight_kg": (
                "For assisted exercises, enter the assistance weight."
            ),
        }
        widgets = {
            "notes": forms.Textarea(attrs={"rows": 3}),
            "video_url": forms.URLInput(
                attrs={"placeholder": "https://www.youtube.com/watch?v=..."}
            ),
            "goal_weight_kg": forms.NumberInput(
                attrs={"min": "0", "step": "0.25"}
            ),
            "goal_reps": forms.NumberInput(attrs={"min": "1"}),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.user = user
        self.fields["weight_progression_direction"].required = False

    def clean_weight_progression_direction(self):
        return (
            self.cleaned_data.get("weight_progression_direction")
            or self.instance.weight_progression_direction
            or ExerciseDefinition.ProgressionDirection.INCREASE
        )

    def clean_video_url(self):
        value = self.cleaned_data.get("video_url", "").strip()

        if not value:
            return ""

        try:
            parsed = urlsplit(value)
            hostname = (parsed.hostname or "").lower()

            if (
                parsed.scheme != "https"
                or parsed.username is not None
                or parsed.password is not None
                or parsed.port not in (None, 443)
            ):
                raise ValueError

            video_id = ""

            if hostname in {"youtu.be", "www.youtu.be"}:
                video_id = parsed.path.strip("/")
            elif hostname in {
                "youtube.com",
                "www.youtube.com",
                "m.youtube.com",
            }:
                if parsed.path == "/watch":
                    video_id = parse_qs(parsed.query).get("v", [""])[0]
                else:
                    parts = parsed.path.strip("/").split("/")
                    if len(parts) == 2 and parts[0] in {
                        "shorts",
                        "embed",
                        "live",
                    }:
                        video_id = parts[1]

            if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
                raise ValueError

        except ValueError:
            raise forms.ValidationError(
                "Enter an HTTPS YouTube video link."
            )

        return f"https://www.youtube.com/watch?v={video_id}"

    def clean(self):
        cleaned_data = super().clean()

        name = cleaned_data.get("name")
        equipment = cleaned_data.get("equipment")

        if name and equipment is not None:
            duplicates = ExerciseDefinition.objects.filter(
                user=self.instance.user,
                name=name,
                equipment=equipment,
            )

            if self.instance.pk:
                duplicates = duplicates.exclude(pk=self.instance.pk)

            if duplicates.exists():
                self.add_error(
                    "name",
                    "This exercise and equipment combination is already "
                    "in your library. Edit the existing entry or use "
                    "different equipment.",
                )

        return cleaned_data

class GymSetForm(forms.ModelForm):
    minutes = forms.IntegerField(
        min_value=0,
        required=False,
        widget=forms.NumberInput(attrs={"min": 0}),
    )
    seconds = forms.IntegerField(
        min_value=0,
        max_value=59,
        required=False,
        widget=forms.NumberInput(attrs={"min": 0, "max": 59}),
    )

    class Meta:
        model = GymSet
        fields = ["set_type", "reps", "weight_kg", "weight_basis"]
        labels = {
            "set_type": "Set type",
            "reps": "Reps",
            "weight_kg": "Weight (kg)",
            "weight_basis": "Weight basis",
        }
        help_texts = {
            "weight_kg": "Use 0 for bodyweight only.",
        }
        widgets = {
            "reps": forms.NumberInput(attrs={"min": 1}),
            "weight_kg": forms.NumberInput(
                attrs={"min": "0", "step": "0.01"}
            ),
        }

    def __init__(self, *args, exercise, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.exercise = exercise
        if exercise.is_duration_only:
            self.fields.pop("set_type")
        if "set_type" in self.fields:
            self.fields["set_type"].required = False
        self.is_timed = (
            exercise.tracking_mode == ExerciseTrackingMode.DURATION
        )

        if self.is_timed:
            self.fields.pop("reps")
            self.fields.pop("weight_kg")
            self.fields.pop("weight_basis")
            if not self.is_bound and self.instance.duration_seconds:
                minutes, seconds = divmod(
                    self.instance.duration_seconds,
                    60,
                )
                self.initial["minutes"] = minutes
                self.initial["seconds"] = seconds
        else:
            self.fields.pop("minutes")
            self.fields.pop("seconds")
            self.fields["reps"].required = True
            self.fields["weight_kg"].required = True
    def clean_set_type(self):
        return (
            self.cleaned_data.get("set_type")
            or self.instance.set_type
            or GymSet.SetType.WORKING
        )
    def clean(self):
        cleaned_data = super().clean()

        if self.is_timed:
            self.instance.reps = None
            self.instance.weight_kg = None
            self.instance.weight_basis = ""
            if "minutes" in self.errors or "seconds" in self.errors:
                return cleaned_data

            duration = (
                (cleaned_data.get("minutes") or 0) * 60
                + (cleaned_data.get("seconds") or 0)
            )

            self.instance.duration_seconds = duration or None

            if duration == 0:
                self.add_error(
                    "minutes",
                    "Enter a duration greater than zero.",
                )
        else:
            self.instance.duration_seconds = None

        return cleaned_data

class GymExerciseForm(forms.ModelForm):
    new_name = forms.CharField(
        label="New exercise / activity",
        max_length=150,
        required=False,
    )
    tracking_mode = forms.ChoiceField(
        label="Log new activity using",
        choices=ExerciseTrackingMode.choices,
        initial=ExerciseTrackingMode.STRENGTH,
        required=False,
        help_text="For a library exercise, its saved mode is used.",
    )
    save_to_library = forms.BooleanField(
        label="Save new exercise to my library",
        required=False,
    )

    class Meta:
        model = GymExercise
        fields = ["definition"]
        labels = {
            "definition": "From your library",
        }

    def __init__(self, *args, user, workout, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.workout = workout

        self.fields["definition"].required = False
        self.fields["definition"].empty_label = (
            "New exercise / activity"
        )
        used_definitions = workout.exercises.filter(
            definition__isnull=False,
        ).values_list("definition_id", flat=True)

        self.fields["definition"].queryset = (
            ExerciseDefinition.objects.filter(user=user)
            .exclude(pk__in=used_definitions)
        )
        self.fields["definition"].error_messages["invalid_choice"] = (
            "Choose an available exercise. For an exercise already "
            "in this workout, log more sets or restore its existing entry."
        )

    def clean(self):
        cleaned_data = super().clean()
        definition = cleaned_data.get("definition")
        new_name = cleaned_data.get("new_name", "")
        save_to_library = cleaned_data.get("save_to_library")

        if definition and new_name:
            raise forms.ValidationError(
                "Choose a library exercise or enter a new name, not both."
            )

        if not definition and not new_name:
            raise forms.ValidationError(
                "Choose an exercise or enter a new activity name."
            )

        if save_to_library and not new_name:
            self.add_error(
                "save_to_library",
                "Enter a new exercise name to save."
            )

        return cleaned_data