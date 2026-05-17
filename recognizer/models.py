from django.db import models
import uuid

class Song_new(models.Model):
    """Song model for PostgreSQL storing metadata and acoustic features."""
    id = models.CharField(primary_key=True, max_length=36, default=uuid.uuid4, editable=False)
    title = models.CharField(max_length=255, db_index=True)
    artist = models.CharField(max_length=255, db_index=True)
    album = models.CharField(max_length=255, null=True, blank=True)
    file_path = models.CharField(max_length=512)
    youtube_url = models.CharField(max_length=512, blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    
    # Audio features
    duration = models.FloatField(default=0)
    tempo = models.FloatField(default=0)
    spectral_centroid = models.FloatField(default=0)
    spectral_bandwidth = models.FloatField(default=0)
    spectral_rolloff = models.FloatField(default=0)
    zero_crossing_rate = models.FloatField(default=0)
    sample_rate = models.IntegerField(default=22050)
    fingerprint_count = models.IntegerField(default=0)
    
    # Match confidence threshold
    @property
    def match_threshold(self):
        """Dynamic match threshold based on song characteristics"""
        # Base threshold
        threshold = 5
        
        # Adjust threshold based on song length
        if self.duration < 30:
            threshold += 3  # Require more matches for very short clips
        elif self.duration > 240:
            threshold -= 1  # Slightly relax for longer songs
            
        # Adjust threshold based on fingerprint density
        if self.fingerprint_count > 0 and self.duration > 0:
            density = self.fingerprint_count / self.duration
            if density < 5:  # Low fingerprint density
                threshold += 2
                
        return max(3, threshold)  # Ensure minimum threshold
    
    class Meta:
        db_table = 'songs_new'
        indexes = [
            models.Index(fields=['title']),
            models.Index(fields=['artist']),
            models.Index(fields=['duration']),
            models.Index(fields=['created_at']),
        ]
        
    def __str__(self):
        return f"{self.title} - {self.artist}"


class MatchHistory(models.Model):
    """
    Store history of matches for analytics and improvement.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    query_id = models.CharField(max_length=36)
    matched_song = models.ForeignKey(Song_new, on_delete=models.CASCADE, related_name='matches')
    match_score = models.FloatField()
    confidence = models.FloatField()
    match_time = models.FloatField()  # Time offset in seconds
    query_duration = models.FloatField()
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        db_table = 'match_history'
        indexes = [
            models.Index(fields=['query_id']),
            models.Index(fields=['matched_song']),
            models.Index(fields=['created_at']),
        ]