import os
import csv
import time
import multiprocessing
import logging
from django.core.management.base import BaseCommand
from recognizer.fingerprints import generate_fingerprint
from django.conf import settings
import librosa
import django

# Fix for multiprocessing with Django
def initialize_django():
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'MusicApp.settings')  # Replace 'MusicApp' with your project name
    django.setup()

# Set up logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Constants
SONGS_FOLDER = os.path.join(settings.MEDIA_ROOT, 'Music')
CSV_FILE_PATH = os.path.join(settings.BASE_DIR, 'songs_list/songs_500(ramesh).csv')
MAX_DURATION_SECONDS = 10 * 60  # 10 minutes in seconds

# Ensure the songs folder exists
os.makedirs(SONGS_FOLDER, exist_ok=True)

class Command(BaseCommand):
    help = "Bulk add songs and their fingerprints to the database with improved performance"

    def add_arguments(self, parser):
        parser.add_argument('--batch-size', type=int, default=1000, help='Number of songs to process in each batch')
        parser.add_argument('--max-workers', type=int, default=None, help='Maximum number of worker processes')
        parser.add_argument('--force-update', action='store_true', help='Update fingerprints for existing songs')

    def handle(self, *args, **kwargs):
        start_time = time.time()
        batch_size = kwargs.get('batch_size', 1000)
        max_workers = kwargs.get('max_workers')
        force_update = kwargs.get('force_update', False)

        # Read songs from CSV
        if not os.path.exists(CSV_FILE_PATH):
            self.stdout.write(self.style.ERROR(f"CSV file not found: {CSV_FILE_PATH}"))
            return

        with open(CSV_FILE_PATH, 'r', encoding="utf-8") as csv_file:
            reader = csv.DictReader(csv_file)
            songs = list(reader)

        self.stdout.write(f"Total songs in CSV: {len(songs)}")
        num_songs = int(input("How many songs do you want to process? "))

        if num_songs > len(songs):
            self.stdout.write(
                self.style.WARNING(f"Only {len(songs)} songs are available in the CSV.")
            )
            num_songs = len(songs)

        songs_to_process = [
            {
                'title': song.get('title'),
                'artist': song.get('artist'),
                'file_path': os.path.join(SONGS_FOLDER, song.get('file_path')),
                'youtube_url': song.get('youtube_url', ''),
                'album': song.get('album', '')  # Added album field
            }
            for song in songs[:num_songs]
        ]

        # Process songs in parallel
        self.stdout.write(f"Starting processing of {len(songs_to_process)} songs...")
        
        # Create a context object to pass additional parameters
        context = {
            'force_update': force_update,
            'batch_size': batch_size
        }
        
        process_songs_in_parallel(songs_to_process, max_workers, context)

        total_time = time.time() - start_time
        self.stdout.write(self.style.SUCCESS(
            f"Completed processing {len(songs_to_process)} songs in {total_time:.2f} seconds"
        ))

def process_songs_in_parallel(songs, max_workers=None, context=None):
    """Process songs in parallel using multiprocessing."""
    if max_workers is None:
        max_workers = max(1, multiprocessing.cpu_count() - 1)
    
    batch_size = context.get('batch_size', 1000)

    # Split songs into batches
    batches = [songs[i:i + batch_size] for i in range(0, len(songs), batch_size)]
    
    # Create a list of arguments for each batch
    batch_args = [(batch, context) for batch in batches]
    
    with multiprocessing.get_context('spawn').Pool(processes=max_workers) as pool:
        results = pool.starmap(process_song_batch, batch_args)

    # Log results
    total_success = sum(result['success'] for result in results)
    total_failures = sum(result['failures'] for result in results)
    total_skipped = sum(result.get('skipped', 0) for result in results)
    total_updated = sum(result.get('updated', 0) for result in results)
    
    logger.info(f"Processed {total_success} songs successfully, {total_failures} failed, "
                f"{total_skipped} skipped, {total_updated} updated")

def get_audio_duration(file_path):
    """Get the duration of an audio file in seconds."""
    try:
        duration = librosa.get_duration(path=file_path)
        return duration
    except Exception as e:
        logger.error(f"Error getting duration for {file_path}: {str(e)}")
        return None

def process_song_batch(song_batch, context=None):
    """Worker function to process a batch of songs."""
    if context is None:
        context = {}
    
    force_update = context.get('force_update', False)
    
    # Initialize Django for this worker process
    initialize_django()
    
    # Import Django models after Django is initialized
    from recognizer.models import Song_new
    from recognizer.database import check_song_exists, store_fingerprints, update_song_metadata
    from django.db import close_old_connections
    
    # Ensure database connections are fresh for this process
    close_old_connections()

    success = 0
    failures = 0
    skipped = 0
    updated = 0

    for song in song_batch:
        try:
            # Extract values with proper defaults
            title = song.get('title', 'Unknown')
            artist = song.get('artist', 'Unknown')
            file_path = song.get('file_path', '')
            youtube_url = song.get('youtube_url', '')
            album = song.get('album', '')
            
            if not os.path.exists(file_path):
                logger.warning(f"File not found: {file_path}")
                failures += 1
                continue
            
            # Check if the song exists first (quick check)
            existing_song_id = check_song_exists(title, artist)
            
            # Check song duration
            duration = get_audio_duration(file_path)
            if duration is None:
                logger.warning(f"Could not determine duration for '{title}' by '{artist}'")
                failures += 1
                continue
                
            if duration > MAX_DURATION_SECONDS:
                logger.info(f"Skipping '{title}' by '{artist}' - duration ({duration:.2f}s) exceeds maximum ({MAX_DURATION_SECONDS}s)")
                skipped += 1
                continue
            
            # Generate fingerprint - this contains all acoustic features
            fingerprint_data = generate_fingerprint(file_path)
            if not fingerprint_data or not fingerprint_data.get('fingerprints'):
                logger.warning(f"No fingerprints generated for '{title}' by '{artist}'")
                failures += 1
                continue
            
            if existing_song_id:
                if force_update:
                    # Update existing song's fingerprints
                    if store_fingerprints(existing_song_id, fingerprint_data):
                        # Update metadata as well
                        update_song_metadata(existing_song_id, title, artist, file_path, album)
                        updated += 1
                        logger.info(f"Updated fingerprints for existing song '{title}' by '{artist}'")
                    else:
                        logger.error(f"Failed to update fingerprints for '{title}' by '{artist}'")
                        failures += 1
                else:
                    logger.info(f"Song '{title}' by '{artist}' already exists. Skipping.")
                    skipped += 1
            else:
                # Insert song into PostgreSQL using Django ORM with all metadata
                metadata = fingerprint_data.get('metadata', {})
                new_song = Song_new.objects.create(
                    title=title,
                    artist=artist,
                    album=album,
                    file_path=file_path,
                    youtube_url=youtube_url,
                    duration=metadata.get('duration', 0),
                    tempo=metadata.get('tempo', 0),
                    spectral_centroid=metadata.get('spectral_centroid', 0),
                    spectral_bandwidth=metadata.get('spectral_bandwidth', 0),
                    spectral_rolloff=metadata.get('spectral_rolloff', 0),
                    zero_crossing_rate=metadata.get('zero_crossing_rate', 0),
                    sample_rate=metadata.get('sample_rate', 22050),
                    fingerprint_count=len(fingerprint_data.get('fingerprints', []))
                )

                # Store fingerprints in Elasticsearch
                if not store_fingerprints(new_song.id, fingerprint_data):
                    logger.error(f"Failed to store fingerprints for '{title}' by '{artist}'")
                    # If fingerprint storage fails, delete the song to maintain consistency
                    new_song.delete()
                    failures += 1
                    continue

                success += 1
                logger.info(f"Successfully processed '{title}' by '{artist}' (duration: {duration:.2f}s, {len(fingerprint_data.get('fingerprints', []))} fingerprints)")
        
        except Exception as e:
            logger.error(f"Error processing song '{song.get('title', 'Unknown')}' by '{song.get('artist', 'Unknown')}': {str(e)}")
            import traceback
            traceback.print_exc()
            failures += 1

    # Clean up any database connections
    close_old_connections()
    
    return {"success": success, "failures": failures, "skipped": skipped, "updated": updated}