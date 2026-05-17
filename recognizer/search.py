import time
import uuid
import logging
import numpy as np
from typing import Dict, List, Tuple, Optional, Any
from collections import Counter, defaultdict
from elasticsearch import Elasticsearch
from django.conf import settings
from django.db.models import Q
import os

from .models import Song_new, MatchHistory
from .database import init_elasticsearch_connection, ES_INDEX
from .fingerprints import generate_fingerprint

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Core parameters for matching
MIN_MATCH_COUNT = 5          # Minimum matches required to consider a song
MIN_CONFIDENCE_SCORE = 0.35  # Minimum confidence score
TIME_TOLERANCE = 2.0         # Time tolerance in seconds for alignment
MAX_RESULTS = 10             # Maximum number of results to return
QUERY_SAMPLE_SIZE = 10000    # Maximum number of hashes to query at once
MATCH_TIME_WINDOW = 60       # Seconds window for time-aligned matches

class MatchResult:
    """Class for storing and evaluating match results"""
    
    def __init__(self, song_id: str, matches: List[Dict[str, Any]], query_duration: float):
        self.song_id = song_id
        self.matches = matches
        self.query_duration = query_duration
        self.match_count = len(matches)
        
        # Calculate alignment-based time offset
        self.time_offsets = [match['db_time'] - match['query_time'] for match in matches]
        self.time_offsets_counter = Counter(
            [round(offset / TIME_TOLERANCE) * TIME_TOLERANCE for offset in self.time_offsets]
        )
        
        # Find the most common time offset
        if self.time_offsets_counter:
            self.dominant_offset, self.dominant_count = self.time_offsets_counter.most_common(1)[0]
        else:
            self.dominant_offset, self.dominant_count = 0, 0
        
        # Calculate aligned matches (matches that fit the dominant time offset)
        self.aligned_matches = [
            match for match in matches
            if abs((match['db_time'] - match['query_time']) - self.dominant_offset) <= TIME_TOLERANCE
        ]
        self.aligned_match_count = len(self.aligned_matches)
        
        # Calculate confidence based on multiple factors
        self._calculate_confidence()
    
    def _calculate_confidence(self) -> None:
        """Calculate match confidence based on various factors"""
        if self.match_count == 0:
            self.confidence = 0.0
            return
            
        # Base confidence from alignment factor
        alignment_ratio = self.aligned_match_count / max(1, self.match_count)
        base_confidence = alignment_ratio * 0.6
        
        # Density factor (how many matches per second)
        density = self.aligned_match_count / max(1, self.query_duration)
        density_factor = min(1.0, density / 3.0) * 0.3
        
        # Continuity factor - check if matches are spread throughout the sample
        if self.aligned_matches:
            times = sorted([match['query_time'] for match in self.aligned_matches])
            coverage = (times[-1] - times[0]) / max(1, self.query_duration)
            continuity_factor = min(1.0, coverage * 1.5) * 0.1
        else:
            continuity_factor = 0
        
        # Calculate final confidence score
        self.confidence = base_confidence + density_factor + continuity_factor
        
        # Apply scaling factor for very low match counts
        if self.aligned_match_count < 5:
            self.confidence *= (self.aligned_match_count / 5.0)
    
    def get_match_info(self) -> Dict[str, Any]:
        """Return dictionary with match information"""
        return {
            'song_id': self.song_id,
            'match_count': self.match_count,
            'aligned_matches': self.aligned_match_count,
            'confidence': round(self.confidence, 3),
            'time_offset': round(self.dominant_offset, 2)
        }

def search_by_audio(audio_file_path: str, match_threshold: Optional[float] = None) -> List[Dict[str, Any]]:
    """
    Search for a song by audio file, returning the best matches
    
    Args:
        audio_file_path: Path to the audio file to search for
        match_threshold: Optional override for confidence threshold
        
    Returns:
        List of matching songs with confidence scores
    """
    start_time = time.time()
    
    try:
        # Verify the file exists
        if not os.path.exists(audio_file_path):
            print(f"Error: Audio file does not exist: {audio_file_path}")
            return []
            
        # Check file size
        file_size = os.path.getsize(audio_file_path)
        print(f"Audio file size: {file_size} bytes")
        
        if file_size == 0:
            print("Error: Audio file is empty")
            return []
            
        # Generate fingerprint for the query audio
        print(f"Generating fingerprint for file: {audio_file_path}")
        query_fingerprint = generate_fingerprint(audio_file_path)
        
        # Check if fingerprints were generated
        if not query_fingerprint.get('hash_time_pairs'):
            print("No fingerprints generated for query audio")
            return []
            
        print(f"Generated {len(query_fingerprint['hash_time_pairs'])} hash-time pairs")
        
        # Create a unique ID for this query for tracking
        query_id = str(uuid.uuid4())
        
        # Get metadata from the fingerprint
        metadata = query_fingerprint.get('metadata', {})
        query_duration = metadata.get('duration', 0)
        print(f"Query audio duration: {query_duration} seconds")
        
        # Perform hash lookup and alignment
        matches = find_matches(query_fingerprint['hash_time_pairs'], query_id)
        print(f"Found {len(matches)} raw matches")
        
        # Process results
        if not matches:
            print("No matches found for query audio")
            return []
        
        # Group matches by song
        song_matches = defaultdict(list)
        for match in matches:
            song_matches[match['song_id']].append(match)
        
        print(f"Matches grouped into {len(song_matches)} songs")
        
        # Create match results for each song
        match_results = []
        for song_id, song_matches_list in song_matches.items():
            result = MatchResult(song_id, song_matches_list, query_duration)
            match_results.append(result)
        
        # Sort by confidence score
        match_results.sort(key=lambda x: x.confidence, reverse=True)
        
        # Filter by confidence threshold
        threshold = match_threshold if match_threshold is not None else MIN_CONFIDENCE_SCORE
        match_results = [r for r in match_results if r.confidence >= threshold]
        
        # Limit results
        match_results = match_results[:MAX_RESULTS]
        print(f"After filtering: {len(match_results)} results")
        
        # Get song details
        results = []
        for result in match_results:
            try:
                song = Song_new.objects.get(id=result.song_id)
                print(f'Match result: {song.title} (ID: {song.id})')
                
                # Check if match exceeds the song's specific threshold
                song_threshold = getattr(song, 'match_threshold', 3.5) / 10.0
                if result.confidence < song_threshold:
                    print(f"Skipping {song.title} - confidence {result.confidence} below threshold {song_threshold}")
                    continue
                    
                match_info = result.get_match_info()
                results.append({
                    'song_id': song.id,
                    'title': song.title,
                    'artist': song.artist,
                    'album': getattr(song, 'album', None),
                    'match_score': result.aligned_match_count,
                    'confidence': match_info['confidence'],
                    'time_offset': match_info['time_offset'],
                    'query_time': round(time.time() - start_time, 3)
                })
                
                # Record match history
                try:
                    MatchHistory.objects.create(
                        query_id=query_id,
                        matched_song=song,
                        match_score=result.aligned_match_count,
                        confidence=match_info['confidence'],
                        match_time=match_info['time_offset'],
                        query_duration=query_duration
                    )
                except Exception as e:
                    print(f"Failed to record match history: {e}")
                
            except Song_new.DoesNotExist:
                print(f"Song with ID {result.song_id} not found in database")
                continue
        
        print(f"Found {len(results)} matches in {time.time() - start_time:.3f} seconds")
        return results
        
    except Exception as e:
        print(f"Error searching by audio: {e}")
        import traceback
        traceback.print_exc()
        return []

def find_matches(hash_time_pairs: List[Dict[str, Any]], query_id: str) -> List[Dict[str, Any]]:
    """
    Find matches for fingerprint hashes using Elasticsearch
    
    Args:
        hash_time_pairs: List of hash and time pairs from query audio
        query_id: Unique ID for this query
        
    Returns:
        List of matches with song IDs and time offsets
    """
    try:
        # Initialize Elasticsearch connection
        es = init_elasticsearch_connection()
        
        all_matches = []
        
        # Process in batches to avoid query size limits
        for i in range(0, len(hash_time_pairs), QUERY_SAMPLE_SIZE):
            batch = hash_time_pairs[i:i + QUERY_SAMPLE_SIZE]
            
            # Extract hashes for querying
            hashes = [item['hash'] for item in batch]
            hash_to_query_time = {item['hash']: item['time_offset'] for item in batch}
            
            # Build Elasticsearch query
            query = {
                "size": 10000,  # Maximum number of matches to return
                "query": {
                    "terms": {
                        "hash": hashes
                    }
                },
                "_source": ["song_id", "hash", "time_offset"]
            }
            
            # Execute query
            response = es.search(index=ES_INDEX, body=query)
            
            # Process matches
            for hit in response["hits"]["hits"]:
                source = hit["_source"]
                hash_value = source["hash"]
                
                if hash_value in hash_to_query_time:
                    match = {
                        "song_id": source["song_id"],
                        "hash": hash_value,
                        "query_time": hash_to_query_time[hash_value],
                        "db_time": source["time_offset"]
                    }
                    all_matches.append(match)
        
        return all_matches
        
    except Exception as e:
        logger.error(f"Error finding matches: {e}")
        return []


def search_by_metadata(title: Optional[str] = None, artist: Optional[str] = None, 
                     album: Optional[str] = None, duration: Optional[float] = None,
                     limit: int = 50) -> List[Dict[str, Any]]:
    """
    Search for songs by metadata fields
    
    Args:
        title: Song title (optional)
        artist: Artist name (optional)
        album: Album name (optional)
        duration: Song duration in seconds (optional)
        limit: Maximum number of results
        
    Returns:
        List of matching songs
    """
    try:
        # Build query
        query = Q()
        
        if title:
            query |= Q(title__icontains=title)
            
        if artist:
            query |= Q(artist__icontains=artist)
            
        if album:
            query |= Q(album__icontains=album)
            
        # Get matching songs
        songs = Song_new.objects.filter(query)
        
        # Filter by duration if provided
        if duration:
            duration_min = max(0, duration * 0.9)  # 10% tolerance
            duration_max = duration * 1.1
            songs = songs.filter(duration__gte=duration_min, duration__lte=duration_max)
        
        # Limit results
        songs = songs[:limit]
        
        results = []
        for song in songs:
            results.append({
                'song_id': song.id,
                'title': song.title,
                'artist': song.artist,
                'album': song.album if hasattr(song, 'album') else None,
                'duration': song.duration,
                'match_type': 'metadata'
            })
        
        return results
        
    except Exception as e:
        logger.error(f"Error searching by metadata: {e}")
        return []


def hybrid_search(audio_file_path: Optional[str] = None, 
                 title: Optional[str] = None, 
                 artist: Optional[str] = None) -> List[Dict[str, Any]]:
    """
    Perform hybrid search using both audio fingerprinting and metadata
    
    Args:
        audio_file_path: Path to audio file (optional)
        title: Song title (optional)
        artist: Artist name (optional)
        
    Returns:
        List of matching songs
    """
    try:
        results = []
        
        # Search by audio if file provided
        if audio_file_path:
            audio_results = search_by_audio(audio_file_path)
            results.extend(audio_results)
        
        # Search by metadata if provided
        if title or artist:
            metadata_results = search_by_metadata(title=title, artist=artist)
            
            # Add metadata results that aren't already in audio results
            existing_song_ids = {r['song_id'] for r in results}
            for result in metadata_results:
                if result['song_id'] not in existing_song_ids:
                    result['confidence'] = 0.3  # Lower confidence for metadata-only matches
                    results.append(result)
        
        # Sort by confidence score
        results.sort(key=lambda x: x.get('confidence', 0), reverse=True)
        
        return results[:MAX_RESULTS]
        
    except Exception as e:
        logger.error(f"Error in hybrid search: {e}")
        return []