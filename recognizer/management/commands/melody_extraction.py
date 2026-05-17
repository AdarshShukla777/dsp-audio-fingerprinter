import librosa
import soundfile as sf
import numpy as np
import crepe
import pretty_midi
import os

# --- Step 1: Load and resample the audio to 16kHz mono ---
def load_audio(filepath):
    y, sr = librosa.load(filepath, sr=16000, mono=True)
    sf.write("temp.wav", y, 16000)
    return "temp.wav"

# --- Step 2: Use CREPE to predict pitch ---
def extract_pitches(audio_file):
    # Load the .wav file into a NumPy array
    y, sr = sf.read(audio_file)  # Use soundfile, not librosa here
    if y.ndim == 2:  # stereo to mono if needed
        y = np.mean(y, axis=1)
    y = np.asfortranarray(y)  # required by crepe
    _, frequency, confidence, _ = crepe.predict(y, sr=sr, step_size=50, verbose=0)
    return frequency, confidence

# --- Step 3: Filter confident pitches and convert to MIDI ---
def to_midi_notes(frequencies, confidence, threshold=0.7):
    midi_notes = []
    for f, c in zip(frequencies, confidence):
        if c > threshold:
            midi_note = librosa.hz_to_midi(f)
            midi_notes.append(int(round(midi_note)))
        else:
            midi_notes.append(None)  # silence or uncertain pitch
    return midi_notes

# --- Step 4: Generate MIDI file ---
def save_as_midi(midi_notes, output_path, duration_per_note=0.05):
    midi = pretty_midi.PrettyMIDI()
    instrument = pretty_midi.Instrument(program=0)

    time = 0
    for note_number in midi_notes:
        if note_number is not None:
            note = pretty_midi.Note(
                velocity=100,
                pitch=note_number,
                start=time,
                end=time + duration_per_note
            )
            instrument.notes.append(note)
        time += duration_per_note

    midi.instruments.append(instrument)
    midi.write(output_path)

# --- Run everything ---
def audio_to_midi_pipeline(input_audio, output_midi):
    processed_audio = load_audio(input_audio)
    freq, conf = extract_pitches(processed_audio)
    notes = to_midi_notes(freq, conf)
    save_as_midi(notes, output_midi)
    os.remove(processed_audio)

# Example usage:
audio_to_midi_pipeline("C:/Users/adarsh.shukla/Music/114_edm_songs(adarsh)/Julian Jordan - Oldskool.mp3", "output.mid")
