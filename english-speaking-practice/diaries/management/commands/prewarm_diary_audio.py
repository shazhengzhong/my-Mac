"""Warm word and sentence audio for current diary versions."""

from django.core.management.base import BaseCommand, CommandError

from diaries.audio_prewarm import prewarm_version_audio
from diaries.models import DiaryEntry


class Command(BaseCommand):
    help = "Generate missing word/sentence audio for current diary versions."

    def add_arguments(self, parser):
        parser.add_argument("--diary", help="Only this diary id.")
        parser.add_argument(
            "--accent",
            choices=("us", "uk"),
            help="Accent to warm (defaults to each owner's accent).",
        )

    def handle(self, *args, **options):
        diaries = DiaryEntry.objects.select_related("owner")
        if options["diary"]:
            diaries = diaries.filter(pk=options["diary"])
            if not diaries.exists():
                raise CommandError("Diary not found.")
        missing = 0
        warmed = 0
        for diary in diaries:
            version = diary.current_version
            if version is None:
                continue
            accent = options["accent"] or diary.owner.accent
            missing += prewarm_version_audio(
                diary.owner_id,
                version.id,
                accent,
            )
            warmed += 1
        self.stdout.write(
            self.style.SUCCESS(
                f"Warmed {warmed} diary version(s); missing={missing}."
            )
        )
