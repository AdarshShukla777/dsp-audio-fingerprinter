import json
import uuid
from typing import Dict, Any, List, Optional, Tuple
from elasticsearch import Elasticsearch, helpers
import logging
from django.db import connection
from django.conf import settings
from .models import Song_new  # Assuming you have a Song model in your models.py

# Set up logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Database connection parameters (replace with your actual credentials)
ES_HOST = 'localhost'
# ES_HOST = 'https://satisfied-bought-gossip-hanging.trycloudflare.com'
ES_PORT = 9200
ES_INDEX = 'audio_fingerprints_latest'
ES_SHARD_COUNT = 5
ES_REPLICA_COUNT = 1
BULK_BATCH_SIZE = 1000  # Number of documents to process in each batch

def init_elasticsearch_connection() -> Elasticsearch:
    """
    Initialize connection to Elasticsearch with improved error handling and connection pooling
    
    Returns:
        Elasticsearch: Elasticsearch client instance
    """
    try:
        # Configure client with updated connection settings
        # The newer Elasticsearch client doesn't accept these options in the host dict
        es = Elasticsearch(
            [{'host': ES_HOST, 'port': ES_PORT, 'scheme': 'http'}],
            # [ES_HOST], 
            timeout=30,
            retry_on_timeout=True,
            max_retries=3
        )
        
        # Create index with optimized settings if it doesn't exist
        if not es.indices.exists(index=ES_INDEX):
            create_optimized_index(es)
        
        return es
    except Exception as e:
        logger.error(f"Error connecting to Elasticsearch: {e}")
        raise
    
def create_optimized_index(es: Elasticsearch) -> None:
    """
    Create Elasticsearch index with optimized settings for audio fingerprinting
    
    Args:
        es: Elasticsearch client
    """
    index_settings = {
        "settings": {
            "number_of_shards": ES_SHARD_COUNT,
            "number_of_replicas": ES_REPLICA_COUNT,
            "refresh_interval": "5s",
            "index": {
                "mapping.total_fields.limit": 2000,
                "max_result_window": 50000
            }
        },
        "mappings": {
            "properties": {
                "song_id": {"type": "keyword", "doc_values": True},
                "hash": {"type": "keyword", "doc_values": True},
                "time_offset": {"type": "float", "doc_values": True}
            }
        }
    }
    
    try:
        es.indices.create(index=ES_INDEX, body=index_settings)
        logger.info(f"Created index {ES_INDEX} with optimized settings")
    except Exception as e:
        logger.error(f"Error creating index: {e}")
        raise

def check_song_exists(title: str, artist: str) -> Optional[str]:
    """
    Check if a song with the same title and artist already exists in PostgreSQL.
    
    Args:
        title: Song title
        artist: Song artist
        
    Returns:
        Existing song ID if found, None otherwise
    """
    try:
        # Case-insensitive search using Django ORM
        existing_song = Song_new.objects.filter(
            title__iexact=title,
            artist__iexact=artist
        ).first()
        
        if existing_song:
            logger.info(f"Found existing song: {existing_song.title} by {existing_song.artist}")
            return existing_song.id
        
        return None
        
    except Exception as e:
        logger.error(f"Error checking for existing song: {e}")
        return None

def store_fingerprints(song_id: str, fingerprint_data: Dict[str, Any]) -> bool:
    """
    Store fingerprints in Elasticsearch and metadata in PostgreSQL with improved efficiency
    
    Args:
        song_id (str): Unique identifier for the song
        fingerprint_data (Dict[str, Any]): Dictionary with fingerprint data
        
    Returns:
        bool: Success status
    """
    try:
        # Check if we have valid fingerprints to store
        if not fingerprint_data["hash_time_pairs"]:
            logger.warning(f"No fingerprints to store for song {song_id}")
            return False
            
        # Store fingerprints in Elasticsearch
        es = init_elasticsearch_connection()
        
        # Generate actions for bulk API
        actions = []
        for hash_time in fingerprint_data["hash_time_pairs"]:
            doc_id = f"{song_id}_{hash_time['hash'][:10]}"
            actions.append({
                "_op_type": "index",
                "_index": ES_INDEX,
                "_id": doc_id,
                "song_id": song_id,
                "hash": hash_time["hash"],
                "time_offset": float(hash_time["time_offset"])
            })
        
        # Use helpers.bulk for more efficient indexing
        if actions:
            success, failed = helpers.bulk(
                es, 
                actions,
                chunk_size=BULK_BATCH_SIZE,
                max_retries=3,
                initial_backoff=2,
                raise_on_error=False
            )
            
            if failed:
                logger.warning(f"Failed to index {len(failed)} documents for song {song_id}")
        
        # Store metadata in PostgreSQL using Django ORM
        metadata = fingerprint_data.get("metadata", {})
        
        # Create new song or update existing one
        song_data = {
            "duration": metadata.get("duration", 0),
            "tempo": metadata.get("tempo", 0),
            "spectral_centroid": metadata.get("spectral_centroid", 0),
            "spectral_bandwidth": metadata.get("spectral_bandwidth", 0) if "spectral_bandwidth" in metadata else 0,
            "spectral_rolloff": metadata.get("spectral_rolloff", 0) if "spectral_rolloff" in metadata else 0,
            "zero_crossing_rate": metadata.get("zero_crossing_rate", 0) if "zero_crossing_rate" in metadata else 0,
            "sample_rate": metadata.get("sample_rate", 22050),
            "fingerprint_count": len(fingerprint_data["fingerprints"])
        }
        
        song, created = Song_new.objects.update_or_create(
            id=song_id,
            defaults=song_data
        )
        
        logger.info(f"Successfully stored {len(actions)} fingerprints for song {song_id}")
        return True
        
    except Exception as e:
        logger.error(f"Error storing fingerprints: {e}")
        import traceback
        traceback.print_exc()
        return False

def update_song_metadata(song_id: str, title: Optional[str] = None, 
                         artist: Optional[str] = None, file_path: Optional[str] = None,
                         album: Optional[str] = None) -> bool:
    """
    Update song metadata in PostgreSQL
    
    Args:
        song_id (str): Song ID
        title (str, optional): Song title
        artist (str, optional): Artist name
        file_path (str, optional): File Path
        album (str, optional): Album name
        
    Returns:
        bool: Success status
    """
    try:
        if not any([title, artist, file_path, album]):
            return True  # Nothing to update
            
        song = Song_new.objects.filter(id=song_id).first()
        if not song:
            logger.warning(f"Song with ID {song_id} not found in database")
            return False
        
        update_fields = []
        
        if title:
            song.title = title
            update_fields.append('title')
            
        if artist:
            song.artist = artist
            update_fields.append('artist')
            
        if file_path:
            song.file_path = file_path
            update_fields.append('file_path')
            
        if album:
            song.album = album
            update_fields.append('album')
        
        # Use update_fields for more efficient update
        if update_fields:
            song.save(update_fields=update_fields)
            logger.info(f"Updated metadata for song {song_id}: {', '.join(update_fields)}")
        
        return True
    
    except Exception as e:
        logger.error(f"Error updating song metadata: {e}")
        return False

def get_song_metadata(song_id: str) -> Dict[str, Any]:
    """
    Get song metadata from PostgreSQL with additional fingerprint metrics
    
    Args:
        song_id (str): Song ID
        
    Returns:
        Dict[str, Any]: Song metadata
    """
    try:
        song = Song_new.objects.filter(id=song_id).first()
        if song:
            # Get fingerprint count from Elasticsearch
            es = init_elasticsearch_connection()
            query = {
                "size": 0,
                "query": {
                    "term": {
                        "song_id": song_id
                    }
                }
            }
            
            result = es.search(index=ES_INDEX, body=query)
            actual_fingerprint_count = result["hits"]["total"]["value"]
            
            return {
                "id": song.id,
                "title": song.title or "Unknown",
                "artist": song.artist or "Unknown",
                "album": song.album or "Unknown",
                "duration": song.duration,
                "tempo": song.tempo,
                "spectral_centroid": song.spectral_centroid,
                "spectral_bandwidth": getattr(song, 'spectral_bandwidth', 0),
                "spectral_rolloff": getattr(song, 'spectral_rolloff', 0),
                "zero_crossing_rate": getattr(song, 'zero_crossing_rate', 0),
                "sample_rate": song.sample_rate,
                "fingerprint_count": actual_fingerprint_count
            }
        else:
            logger.warning(f"Song with ID {song_id} not found")
            return {}
    
    except Exception as e:
        logger.error(f"Error getting song metadata: {e}")
        return {}

def delete_song(song_id: str) -> bool:
    """
    Delete a song from the database with improved deletion strategy
    
    Args:
        song_id (str): Song ID
        
    Returns:
        bool: Success status
    """
    try:
        # Delete from PostgreSQL first
        deleted_count = Song_new.objects.filter(id=song_id).delete()[0]
        if deleted_count == 0:
            logger.warning(f"Song {song_id} not found in PostgreSQL")
        
        # Delete from Elasticsearch using delete-by-query
        es = init_elasticsearch_connection()
        
        query = {
            "query": {
                "term": {
                    "song_id": song_id
                }
            }
        }
        
        # Delete by query is more efficient for large numbers of documents
        result = es.delete_by_query(
            index=ES_INDEX,
            body=query,
            refresh=True,
            conflicts="proceed"
        )
        
        deleted_docs = result.get("deleted", 0)
        logger.info(f"Deleted song {song_id} and {deleted_docs} fingerprint documents")
        
        return True
    
    except Exception as e:
        logger.error(f"Error deleting song: {e}")
        return False

def get_all_songs(limit: int = 100, offset: int = 0) -> List[Dict[str, Any]]:
    """
    Get a list of all songs in the database with pagination
    
    Args:
        limit (int): Maximum number of songs to return
        offset (int): Offset for pagination
        
    Returns:
        List[Dict[str, Any]]: List of song metadata
    """
    try:
        # Get songs with efficient pagination
        songs = Song_new.objects.all().order_by('-created_at')[offset:offset + limit]
        
        result = []
        for song in songs:
            result.append({
                "id": song.id,
                "title": song.title or "Unknown",
                "artist": song.artist or "Unknown",
                "album": song.album or "Unknown",
                "duration": song.duration,
                "tempo": song.tempo,
                "spectral_centroid": song.spectral_centroid,
                "fingerprint_count": song.fingerprint_count
            })
        
        return result
    
    except Exception as e:
        logger.error(f"Error getting songs: {e}")
        return []

def get_song_count() -> int:
    """
    Get the total number of songs in the database
    
    Returns:
        int: Number of songs
    """
    try:
        return Song_new.objects.count()
    
    except Exception as e:
        logger.error(f"Error getting song count: {e}")
        return 0

def get_elasticsearch_stats() -> Dict[str, Any]:
    """
    Get detailed Elasticsearch index statistics
    
    Returns:
        Dict[str, Any]: Statistics about the index
    """
    try:
        es = init_elasticsearch_connection()
        
        # Get index stats
        stats = es.indices.stats(index=ES_INDEX)
        
        # Get cluster health
        health = es.cluster.health(index=ES_INDEX)
        
        return {
            "doc_count": stats["_all"]["primaries"]["docs"]["count"],
            "size_in_bytes": stats["_all"]["primaries"]["store"]["size_in_bytes"],
            "index_name": ES_INDEX,
            "health_status": health["status"],
            "shards": {
                "total": health["number_of_shards"],
                "active": health["active_shards"],
                "relocating": health["relocating_shards"],
            }
        }
    
    except Exception as e:
        logger.error(f"Error getting Elasticsearch stats: {e}")
        return {}

def optimize_index() -> bool:
    """
    Optimize the Elasticsearch index for better performance
    
    Returns:
        bool: Success status
    """
    try:
        es = init_elasticsearch_connection()
        
        # Force merge to optimize storage
        es.indices.forcemerge(
            index=ES_INDEX,
            max_num_segments=5  # Target number of segments
        )
        
        # Refresh the index
        es.indices.refresh(index=ES_INDEX)
        
        return True
        
    except Exception as e:
        logger.error(f"Error optimizing index: {e}")
        return False