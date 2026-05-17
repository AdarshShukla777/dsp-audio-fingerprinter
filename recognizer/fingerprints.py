import librosa
import numpy as np
import hashlib
from scipy.ndimage import maximum_filter
from scipy.signal import find_peaks
from typing import List, Tuple, Dict, Any

# Core parameters
PEAK_NEIGHBORHOOD_SIZE = 30 
HASH_FAN_VALUE = 15 
MIN_TIME_DELTA = 1 
MAX_TIME_DELTA = 200
FREQ_BINS = 256  
FREQUENCY_BANDS = [0, 10, 20, 40, 80, 160, 256] 

def compute_melspectrogram(y: np.ndarray, sr: int) -> np.ndarray:
    """
    Compute mel-scaled spectrogram with improved parameters.
    
    Args:
        y (np.ndarray): Audio time series
        sr (int): Sampling rate
    
    Returns:
        np.ndarray: Mel-scaled spectrogram
    """
    # Pre-processing: apply normalization and remove silence
    y = librosa.effects.preemphasis(y, coef=0.97)  # Pre-emphasis to boost high frequencies
    
    # Normalize audio
    y = y / (np.max(np.abs(y)) + 1e-6)
    
    mel_spect = librosa.feature.melspectrogram(
        y=y,
        sr=sr,
        n_mels=FREQ_BINS,
        fmax=sr/2,
        n_fft=2048,  # Increased from default for better frequency resolution
        hop_length=512,
        power=2.0  # Square power for better dynamic range
    )
    
    # Convert to dB scale with improved dynamic range
    mel_db = librosa.power_to_db(mel_spect, ref=np.max, top_db=80)
    
    return mel_db

def calculate_dynamic_threshold(spectrogram: np.ndarray) -> Tuple[float, np.ndarray]:
    """
    Calculate an improved dynamic threshold based on the spectrogram characteristics.
    
    Args:
        spectrogram (np.ndarray): Input spectrogram
    
    Returns:
        Tuple[float, np.ndarray]: Global threshold value and per-frequency band thresholds
    """
    # Calculate frequency band specific thresholds
    band_thresholds = np.zeros(len(FREQUENCY_BANDS)-1)
    
    for i in range(len(FREQUENCY_BANDS)-1):
        band_start = FREQUENCY_BANDS[i]
        band_end = FREQUENCY_BANDS[i+1]
        band_data = spectrogram[band_start:band_end, :]
        
        # Calculate noise floor and peak values
        noise_floor = np.percentile(band_data, 20)
        peak_value = np.percentile(band_data, 95)
        
        # Set threshold based on signal-to-noise ratio
        snr = peak_value - noise_floor
        band_thresholds[i] = noise_floor + (snr * 0.6)
    
    # Global threshold based on whole spectrogram
    global_noise_floor = np.percentile(spectrogram, 15)
    global_peak = np.percentile(spectrogram, 97)
    global_snr = global_peak - global_noise_floor
    
    # Dynamic global threshold
    global_threshold = global_noise_floor + (global_snr * 0.55)
    
    return global_threshold, band_thresholds

def find_peaks(spectrogram: np.ndarray) -> Tuple[np.ndarray, int]:
    """
    Enhanced peak finding using multi-band thresholding for robust feature detection.
    
    Args:
        spectrogram (np.ndarray): Input spectrogram
    
    Returns:
        Tuple[np.ndarray, int]: Array of peak coordinates and total number of peaks considered
    """
    # Get dynamic thresholds
    global_threshold, band_thresholds = calculate_dynamic_threshold(spectrogram)
    
    # Apply local maximum filter with improved neighborhood size
    local_max = maximum_filter(spectrogram, size=PEAK_NEIGHBORHOOD_SIZE) == spectrogram
    
    # Initialize peak mask
    peak_mask = np.zeros_like(spectrogram, dtype=bool)
    
    # Apply band-specific thresholding
    for i in range(len(FREQUENCY_BANDS)-1):
        band_start = FREQUENCY_BANDS[i]
        band_end = FREQUENCY_BANDS[i+1]
        
        # Apply threshold to this frequency band
        band_mask = spectrogram[band_start:band_end, :] > band_thresholds[i]
        peak_mask[band_start:band_end, :] = band_mask
    
    # Combine local maxima and threshold masks
    peak_candidates = local_max & peak_mask
    
    # Store the total number of peak candidates for reporting
    total_peak_candidates = np.sum(peak_candidates)
    
    # Extract target density of peaks - aiming for 30-50 peaks per second
    rows, cols = spectrogram.shape
    total_seconds = cols / 43  # Assuming 512 hop length at 22050Hz
    target_peaks = int(min(5000, max(30 * total_seconds, 100)))  # At least 100 peaks, max 5000
    
    # Get top N peaks by amplitude
    if np.sum(peak_candidates) > target_peaks:
        peak_values = spectrogram[peak_candidates]
        threshold_idx = max(0, len(peak_values) - target_peaks)
        if threshold_idx < len(peak_values):
            amplitude_threshold = np.sort(peak_values)[threshold_idx]
            peak_mask = peak_candidates & (spectrogram >= amplitude_threshold)
        else:
            peak_mask = peak_candidates
    else:
        peak_mask = peak_candidates
    
    # Find peaks as coordinates
    peaks = np.argwhere(peak_mask)
    
    # Ensure we have sufficient peaks
    if len(peaks) < 10:
        # Fallback method: find more peaks by relaxing thresholds
        relaxed_threshold = global_threshold * 0.85
        relaxed_mask = local_max & (spectrogram > relaxed_threshold)
        peaks = np.argwhere(relaxed_mask)
    
    return peaks, total_peak_candidates

def create_constellation_map(peaks: np.ndarray) -> List[Tuple[int, int]]:
    """
    Create a constellation map of frequency-time points.
    
    Args:
        peaks (np.ndarray): Array of peak coordinates (frequency, time).
    
    Returns:
        List[Tuple[int, int]]: List of (frequency, time) tuples.
    """
    if len(peaks) == 0:
        return []
        
    # Sort by time (column) then by frequency (row)
    peaks = peaks[np.lexsort((peaks[:, 0], peaks[:, 1]))]
    
    # Convert to list of tuples
    constellation_points = [(int(freq), int(time)) for freq, time in peaks]
    
    return constellation_points

def generate_hash(freq1: int, freq2: int, delta_t: int, delta_f: int) -> str:
    """
    Generate a robust hash from frequency and time information.
    
    Args:
        freq1 (int): Anchor frequency
        freq2 (int): Target frequency
        delta_t (int): Time difference
        delta_f (int): Frequency difference
        
    Returns:
        str: Hash value
    """
    # Quantize delta_t to improve robustness
    delta_t_quantized = int(delta_t / 2) * 2
    
    # Create input for hash function
    hash_input = f"{freq1}|{freq2}|{delta_t_quantized}|{delta_f}"
    
    # Use SHA-256 hash and take first 16 characters for efficiency
    return hashlib.sha256(hash_input.encode('utf-8')).hexdigest()[:16]

import mutagen
import os

def extract_metadata_with_mutagen(file_path, original_filename=None):
    title = "Unknown"
    artist = "Unknown"
    album = "Unknown"
    
    if original_filename:
        title = os.path.splitext(os.path.basename(original_filename))[0]
    
    try:
        audio = mutagen.File(file_path, easy=True)
        if audio is None:
            audio = mutagen.File(file_path)
            
        if audio and hasattr(audio, 'tags') and audio.tags:
            tags = audio.tags
            
            def get_tag(keys):
                for k in keys:
                    if k in tags:
                        v = tags[k]
                        return str(v[0]) if isinstance(v, list) else str(v)
                return None
            
            t = get_tag(['title', 'TIT2'])
            a = get_tag(['artist', 'TPE1'])
            al = get_tag(['album', 'TALB'])
            
            if t: title = t
            if a: artist = a
            if al: album = al
    except Exception:
        pass
        
    return {"title": title, "artist": artist, "album": album}

def generate_fingerprint(audio_file_path: str, original_filename: str = None) -> Dict[str, Any]:
    """
    Generate improved fingerprint hashes for a given audio file.
    
    Args:
        audio_file_path (str): Path to the audio file.
        original_filename (str, optional): Original name of the file for metadata fallback.
    
    Returns:
        Dict[str, Any]: Dictionary with fingerprint data and audio metadata
    """
    try:
        # Loading and preprocess audio - using consistent sample rate for DB and visualization
        sample_rate = 22050  # Sample rate used for DB storage
        y, sr = librosa.load(audio_file_path, sr=sample_rate, mono=True)
        
        # Get audio duration and other metadata
        duration = librosa.get_duration(y=y, sr=sr)
        
        # Remove leading silence
        y, _ = librosa.effects.trim(y, top_db=30)
        
        # Computing mel-scaled spectrogram
        mel_spect = compute_melspectrogram(y, sr)
        
        # Finding peaks in the spectrogram - now returns total peak candidates too
        peaks, total_peak_candidates = find_peaks(mel_spect)
        
        # Creating constellation map
        constellation_points = create_constellation_map(peaks)
        total_peaks_selected = len(constellation_points)
        
        fingerprints = []
        hash_time_pairs = []  # Store hash with its time position for database
        connections = []  # Store connections for visualization
        anchor_points = []  # Store anchor points for visualization
        target_points = []  # Store target points for visualization
        
        # Generate hashes using combinatorial pairing with fan-out
        for i, anchor in enumerate(constellation_points):
            # Only process every N points as anchors to reduce computation
            if i % 2 != 0 and len(constellation_points) > 100:
                continue
                
            freq1, time1 = anchor
            anchor_points.append({"freq": freq1, "time": time1})
            
            # Look ahead for target points
            for j in range(1, min(HASH_FAN_VALUE, len(constellation_points) - i)):
                target = constellation_points[i + j]
                
                freq2, time2 = target
                
                # Calculate deltas
                delta_t = time2 - time1
                delta_f = freq2 - freq1
                
                # Only create fingerprints for points within valid time delta
                if MIN_TIME_DELTA <= delta_t <= MAX_TIME_DELTA:
                    hash_value = generate_hash(freq1, freq2, delta_t, delta_f)
                    fingerprints.append(hash_value)
                    
                    # Store time position for better matching
                    hash_time_pairs.append({
                        "hash": hash_value,
                        "time_offset": time1
                    })
                    
                    # Store connection for visualization
                    connections.append({
                        "x1": time1,
                        "y1": freq1,
                        "x2": time2,
                        "y2": freq2
                    })
                    
                    # Add to target points for visualization
                    target_points.append({"freq": freq2, "time": time2})
        
        # Extract additional audio features for metadata
        mutagen_meta = extract_metadata_with_mutagen(audio_file_path, original_filename)
        
        # Calculate tempo with improved accuracy
        onset_env = librosa.onset.onset_strength(y=y, sr=sr)
        tempo, _ = librosa.beat.beat_track(onset_envelope=onset_env, sr=sr)
        
        # Calculate spectral features
        spectral_centroid = np.mean(librosa.feature.spectral_centroid(y=y, sr=sr))
        spectral_bandwidth = np.mean(librosa.feature.spectral_bandwidth(y=y, sr=sr))
        spectral_rolloff = np.mean(librosa.feature.spectral_rolloff(y=y, sr=sr))
        
        # Calculate zero-crossing rate for additional differentiation
        zcr = np.mean(librosa.feature.zero_crossing_rate(y=y))
        
        # Calculate frequency points for the y-axis (in Hz) for visualization
        freq_points = librosa.mel_frequencies(n_mels=FREQ_BINS, fmin=0, fmax=sr/2)
        
        # Generate time points for the x-axis (convert frame indices to seconds)
        time_points = np.arange(mel_spect.shape[1]) * 512 / sr
        
        # Create visualization data in the same format as previously expected
        constellation_x = [point["time"] * 512 / sr for point in anchor_points + target_points]
        constellation_y = [freq_points[point["freq"]] for point in anchor_points + target_points]
        
        # Also create connection data in the visualization format
        connection_data = []
        for conn in connections:
            connection_data.append({
                "x1": conn["x1"] * 512 / sr,
                "y1": freq_points[conn["y1"]],
                "x2": conn["x2"] * 512 / sr,
                "y2": freq_points[conn["y2"]]
            })
        
        return {
            "fingerprints": fingerprints,
            "hash_time_pairs": hash_time_pairs,
            "metadata": {
                "title": mutagen_meta["title"],
                "artist": mutagen_meta["artist"],
                "album": mutagen_meta["album"],
                "duration": float(duration),
                "tempo": float(tempo),
                "spectral_centroid": float(spectral_centroid),
                "spectral_bandwidth": float(spectral_bandwidth),
                "spectral_rolloff": float(spectral_rolloff),
                "zero_crossing_rate": float(zcr),
                "sample_rate": sr,
                "num_fingerprints": len(fingerprints),
                "total_peaks_found": int(total_peak_candidates),  # Added for visualization
                "total_peaks_selected": total_peaks_selected,     # Added for visualization
                "total_fingerprints": len(fingerprints)           # Added for visualization
            },
            "visualization_data": {
                "spectrogram": {
                    "values": mel_spect.tolist(),
                    "time_points": time_points.tolist(),
                    "freq_points": freq_points.tolist(),
                },
                "constellation_map": {
                    "x": constellation_x,
                    "y": constellation_y,
                },
                "connections": connection_data,
                "anchor_points": [{"x": ap["time"] * 512 / sr, "y": freq_points[ap["freq"]]} for ap in anchor_points],
                "target_points": [{"x": tp["time"] * 512 / sr, "y": freq_points[tp["freq"]]} for tp in target_points],
                "audio_info": {
                    "duration": float(duration),
                    "sample_rate": sr,
                    "total_frames": mel_spect.shape[1],
                }
            }
        }
    
    except Exception as e:
        print(f"Error generating fingerprint: {e}")
        import traceback
        traceback.print_exc()
        return {"fingerprints": [], "hash_time_pairs": [], "metadata": {}, "visualization_data": None}

def get_visualization_data(audio_file_path: str, original_filename: str = None) -> dict:
    """
    Generate visualization data by leveraging the generate_fingerprint function to ensure consistency.
    
    Args:
        audio_file_path (str): Path to the audio file.
        original_filename (str, optional): Original name of the file for metadata fallback.
    
    Returns:
        dict: Dictionary containing spectrogram and constellation map data
    """
    try:
        # Use the same fingerprint generation function to ensure consistency
        result = generate_fingerprint(audio_file_path, original_filename)
        
        if "visualization_data" in result and result["visualization_data"]:
            vis_data = result["visualization_data"]
            vis_data["metadata"] = result["metadata"]
            
            return {
                "success": True,
                "data": vis_data,
                "stats": {
                    "total_peaks_found": result["metadata"].get("total_peaks_found", 0),
                    "total_peaks_selected": result["metadata"].get("total_peaks_selected", 0),
                    "total_fingerprints": result["metadata"].get("total_fingerprints", 0)
                }
            }
        else:
            return {
                "success": False,
                "error": "Failed to generate visualization data"
            }
    
    except Exception as e:
        import traceback
        traceback.print_exc()
        return {
            "success": False,
            "error": str(e),
            "traceback": traceback.format_exc()
        }