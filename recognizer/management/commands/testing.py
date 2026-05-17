import csv
from django.core.management.base import BaseCommand
from recognizer.models import Song_new


class Command(BaseCommand):
    help = 'Exports every 20th song title to a CSV file with intro, mid, and outro columns.'

    def handle(self, *args, **kwargs):
        songs = Song_new.objects.all().order_by('id')
        songs_to_export = [songs[i] for i in range(19, songs.count(), 20)]

        with open('testing_list.csv', mode='w', newline='', encoding='utf-8') as csvfile:
            writer = csv.writer(csvfile)
            writer.writerow(['title', 'intro', 'mid', 'outro'])

            for song in songs_to_export:
                writer.writerow([song.title, '', '', ''])

        self.stdout.write(self.style.SUCCESS(f"{len(songs_to_export)} songs exported to 'testing_list.csv'"))
