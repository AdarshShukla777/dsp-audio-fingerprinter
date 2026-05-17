from django.http import JsonResponse
from .fingerprints import generate_fingerprint
from django.views.decorators.csrf import csrf_exempt
from django.shortcuts import render
from .models import Song_new
from .database import store_fingerprints, check_song_exists
from .search import search_by_audio
from .fingerprints import get_visualization_data
import uuid
from django.views.decorators.http import require_http_methods

import time
import os
import pyaudio
import logging
import tempfile
from threading import Thread
import wave

logger = logging.getLogger(__name__)

# Constants
UPLOAD_FOLDER = "uploads"
if not os.path.exists(UPLOAD_FOLDER):
    os.makedirs(UPLOAD_FOLDER)

# PyAudio configuration
CHUNK = 1024
FORMAT = pyaudio.paInt16
CHANNELS = 1
RATE = 44100

def record_audio(file_path: str, record_seconds: int = 10):
    """Record audio using PyAudio and save it to a file."""
    audio = pyaudio.PyAudio()

    # Start recording
    stream = audio.open(
        format=FORMAT,
        channels=CHANNELS,
        rate=RATE,
        input=True,
        frames_per_buffer=CHUNK
    )

    frames = []
    logger.info("Recording started...")

    for _ in range(0, int(RATE / CHUNK * record_seconds)):
        data = stream.read(CHUNK)
        frames.append(data)

    logger.info("Recording finished.")

    # Stop and close the stream
    stream.stop_stream()
    stream.close()
    audio.terminate()

    # Save the recorded data as a WAV file
    with wave.open(file_path, 'wb') as wf:
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(audio.get_sample_size(FORMAT))
        wf.setframerate(RATE)
        wf.writeframes(b''.join(frames))

@csrf_exempt
def recognize_song(request):
    """Handle live audio recording and search."""
    if request.method != 'POST':
        return JsonResponse({
            "status": "error",
            "message": "Invalid request method!"
        }, status=405)

    try:
        # Handle the recording method
        recording_method = request.POST.get('method', 'live')
        print(f"Recording method: {recording_method}")
        if recording_method == 'live':
            # Generate a unique file name for the recording
            live_audio_file = os.path.join(
                UPLOAD_FOLDER,
                f"live_audio_{int(time.time())}.wav"
            )
            
            # Record audio duration (default: 10 seconds)
            record_seconds = int(request.POST.get('duration', 10))
            
            # Record audio using PyAudio
            record_audio(live_audio_file, record_seconds)
            audio_file_path = live_audio_file
            
        elif recording_method == 'upload':
            # Process uploaded file
            if 'audio_file' not in request.FILES:
                
                return JsonResponse({
                    "status": "error",
                    "message": "No audio file provided!"
                }, status=400)
            
            print(request.FILES)    
            uploaded_file = request.FILES['audio_file']

            audio_file_path = os.path.join(
                UPLOAD_FOLDER,
                f"upload_{int(time.time())}_{uploaded_file.name}"
            )
            
            with open(audio_file_path, 'wb+') as destination:
                for chunk in uploaded_file.chunks():
                    destination.write(chunk)
        else:
            return JsonResponse({
                "status": "error",
                "message": "Invalid recording method specified!"
            }, status=400)

        # Pass the audio file path directly to search_by_audio instead of generating fingerprint here
        # Let search_by_audio handle the fingerprint generation
        matching_songs = search_by_audio(audio_file_path)

        print(f"audio file:{audio_file_path}")

        # Clean up the audio file
        if os.path.exists(audio_file_path):
            os.remove(audio_file_path)

        # Filter results by confidence score instead of similarity_percentage
        filtered_songs = [
            song for song in matching_songs if song['confidence'] > 0.05  # Using 0.05 as threshold (5%)
        ]

        if filtered_songs:
            return JsonResponse({
                "status": "success",
                "matching_songs": filtered_songs[:5]  # Return top 5 matches
            })

        return JsonResponse({
            "status": "not_found",
            "message": "No matching songs found!"
        }, status=404)

    except Exception as e:
        logger.error(f"Error in recognize_song: {str(e)}")
        return JsonResponse({
            "status": "error",
            "message": f"An error occurred: {str(e)}"
        }, status=500)
    
@csrf_exempt
def add_song(request):
    if request.method == 'POST':
        title = request.POST.get('title')
        artist = request.POST.get('artist')
        
        if not all([title, artist]):
            return JsonResponse({"status": "error", "message": "Missing title or artist"}, status=400)
        
        # Handle file upload
        if 'audio_file' not in request.FILES:
            return JsonResponse({"status": "error", "message": "No audio file provided"}, status=400)
        
        audio_file = request.FILES['audio_file']
        file_path = ""
        
        try:
            # Check if song already exists
            existing_song_id = check_song_exists(title, artist)
            
            if existing_song_id:
                logger.info(f"Song already exists: {title} by {artist}")
                return JsonResponse({
                    "status": "warning",
                    "song_id": str(existing_song_id),
                    "message": "Song already exists in the database"
                })
            
            # Save the uploaded file
            file_path = os.path.join(UPLOAD_FOLDER, f"{int(time.time())}_{audio_file.name}")
            with open(file_path, 'wb+') as destination:
                for chunk in audio_file.chunks():
                    destination.write(chunk)
            
            # YouTube URL is optional
            youtube_url = request.POST.get('youtube_url', '')
            
            # Save song metadata to PostgreSQL
            song = Song_new.objects.create(
                title=title,
                artist=artist,
                file_path=file_path,
                youtube_url=youtube_url
            )
            
            # Generate fingerprints in a background task
            def process_fingerprints():
                try:
                    fingerprints = generate_fingerprint(file_path)
                    store_fingerprints(song.id, fingerprints)
                    logger.info(f"Successfully processed fingerprints for song ID {song.id}")
                except Exception as e:
                    logger.error(f"Error processing fingerprints: {e}", exc_info=True)
            
            # Start fingerprint processing in background
            Thread(target=process_fingerprints).start()
            
            return JsonResponse({
                "status": "success", 
                "song_id": str(song.id),
                "message": "Song added and fingerprinting started"
            })
            
        except Exception as e:
            logger.error(f"Error adding song: {e}", exc_info=True)
            # Clean up the file if there was an error
            if os.path.exists(file_path):
                os.remove(file_path)
            return JsonResponse({"status": "error", "message": str(e)}, status=500)
    
    return JsonResponse({"status": "error", "message": "Invalid request method"}, status=405)


from .database import ES_HOST, ES_PORT, ES_INDEX, init_elasticsearch_connection

@csrf_exempt
@require_http_methods(["POST"])
def visualize_audio(request):
    """
    Process an uploaded audio file and generate visualization data
    """
    if 'audio_file' not in request.FILES:
        return JsonResponse({"success": False, "error": "No audio file provided"})
        
    audio_file = request.FILES['audio_file']
    if not audio_file.name:
        return JsonResponse({"success": False, "error": "No selected file"})
        
    # Create temporary file path in the same UPLOAD_FOLDER to avoid permission/path issues
    ext = os.path.splitext(audio_file.name)[1]
    filename = f"temp_viz_{uuid.uuid4().hex}{ext}"
    filepath = os.path.join(UPLOAD_FOLDER, filename)
        
    try:
        # Save uploaded file to temporary location
        with open(filepath, 'wb+') as destination:
            for chunk in audio_file.chunks():
                destination.write(chunk)
    except Exception as e:
        return JsonResponse({"success": False, "error": f"File save failed: {str(e)}"})
        
    try:
        # Process the audio file
        result = get_visualization_data(filepath, original_filename=audio_file.name)
                
        # Clean up temporary file
        if os.path.exists(filepath):
            os.remove(filepath)
                
        return JsonResponse(result)
        
    except Exception as e:
        # Clean up temporary file if it exists
        if os.path.exists(filepath):
            os.remove(filepath)
                    
        return JsonResponse({
            "success": False,
            "error": str(e)
        })

@csrf_exempt
@require_http_methods(["GET"])
def visualize_db_song(request, song_id=None):
    """
    Get fingerprint visualization data for a song from the database
    """
    if not song_id:
        return JsonResponse({"success": False, "error": "No song ID provided"})
        
    try:
        # Get song metadata from PostgreSQL
        song = Song_new.objects.filter(id=song_id).first()
        
        if not song:
            return JsonResponse({"success": False, "error": f"Song with ID {song_id} not found"})
        
        # Initialize Elasticsearch connection
        es = init_elasticsearch_connection()
        
        # Query fingerprints for this song
        query = {
            "size": 10000,  # Increase if needed, but be mindful of performance
            "query": {
                "term": {
                    "song_id": song_id
                }
            }
        }
        
        result = es.search(index=ES_INDEX, body=query)
        
        # Extract fingerprint time offsets
        time_offsets = []
        for hit in result["hits"]["hits"]:
            time_offsets.append(hit["_source"]["time_offset"])
            
        # Create a density timeline (bucketed by 0.5 seconds)
        density_x = []
        density_y = []
        if time_offsets:
            max_time = max(time_offsets)
            bucket_size = 0.5
            num_buckets = int(max_time / bucket_size) + 1
            buckets = [0] * num_buckets
            
            for t in time_offsets:
                bucket_idx = int(t / bucket_size)
                buckets[bucket_idx] += 1
                
            for i in range(num_buckets):
                density_x.append(i * bucket_size)
                density_y.append(buckets[i])
        
        # Create visualization data structure
        visualization_data = {
            "success": True,
            "data": {
                "density_timeline": {
                    "x": density_x,
                    "y": density_y,
                },
                "audio_info": {
                    "duration": song.duration,
                    "sample_rate": song.sample_rate,
                },
                "metadata": {
                    "title": song.title,
                    "artist": song.artist,
                    "album": song.album,
                    "tempo": song.tempo,
                    "spectral_centroid": song.spectral_centroid,
                    "spectral_bandwidth": getattr(song, 'spectral_bandwidth', 0),
                    "spectral_rolloff": getattr(song, 'spectral_rolloff', 0),
                    "zero_crossing_rate": getattr(song, 'zero_crossing_rate', 0)
                }
            },
            "stats": {
                "total_peaks_found": 0,
                "total_peaks_selected": 0,
                "total_fingerprints": len(time_offsets)
            }
        }
        
        return JsonResponse(visualization_data)
    
    except Exception as e:
        logger.error(f"Error getting fingerprint visualization data: {e}")
        import traceback
        return JsonResponse({
            "success": False,
            "error": str(e),
            "traceback": traceback.format_exc()
        })

@csrf_exempt
@require_http_methods(["GET"])
def get_song_list(request):
    """
    Get a list of all songs in the database with pagination
    """
    try:
        page = int(request.GET.get('page', 1))
        page_size = int(request.GET.get('page_size', 20))
        search_query = request.GET.get('search', '').strip()
        
        offset = (page - 1) * page_size
        
        query = Song_new.objects.all()
        if search_query:
            query = query.filter(title__icontains=search_query) | query.filter(artist__icontains=search_query)
            
        total_count = query.count()
        songs = query.order_by('-created_at')[offset:offset + page_size]
        
        result = []
        for song in songs:
            result.append({
                "id": song.id,
                "title": song.title or "Unknown",
                "artist": song.artist or "Unknown",
                "album": song.album or "Unknown",
                "duration": song.duration,
                "fingerprint_count": song.fingerprint_count
            })
        
        return JsonResponse({
            "success": True,
            "songs": result,
            "total_count": total_count,
            "page": page,
            "page_size": page_size,
            "total_pages": (total_count + page_size - 1) // page_size
        })
    
    except Exception as e:
        logger.error(f"Error getting song list: {e}")
        return JsonResponse({"success": False, "error": str(e)})

@csrf_exempt
@require_http_methods(["GET"])
def get_song_detail(request, song_id):
    """Get full metadata for a single song"""
    try:
        song = Song_new.objects.filter(id=song_id).first()
        if not song:
            return JsonResponse({"success": False, "error": "Song not found"}, status=404)
            
        return JsonResponse({
            "success": True,
            "song": {
                "id": song.id,
                "title": song.title,
                "artist": song.artist,
                "album": song.album,
                "duration": song.duration,
                "tempo": song.tempo,
                "spectral_centroid": song.spectral_centroid,
                "fingerprint_count": song.fingerprint_count,
                "created_at": song.created_at.isoformat()
            }
        })
    except Exception as e:
        return JsonResponse({"success": False, "error": str(e)})


def index(request):
    """Render the main landing page"""
    return render(request, 'index.html')

def visualize_page(request):
    """Render the visualization page"""
    return render(request, 'visualization.html')