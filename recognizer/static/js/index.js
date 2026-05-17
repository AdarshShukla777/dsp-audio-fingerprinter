document.addEventListener('DOMContentLoaded', () => {
    // DOM Elements
    const recordBtn = document.getElementById('recordBtn');
    const audioUpload = document.getElementById('audioUpload');
    const statusText = document.getElementById('statusText');
    const resultCard = document.getElementById('resultCard');
    const searchInput = document.getElementById('searchInput');
    const songGrid = document.getElementById('songGrid');
    
    // Pagination state
    let currentPage = 1;
    const pageSize = 12;
    let currentSearch = '';
    
    // Initialization
    fetchSongs();
    
    // Event Listeners
    recordBtn.addEventListener('click', startRecording);
    audioUpload.addEventListener('change', handleFileUpload);
    
    searchInput.addEventListener('input', debounce((e) => {
        currentSearch = e.target.value;
        currentPage = 1;
        fetchSongs();
    }, 500));
    
    document.getElementById('prevPage').addEventListener('click', () => {
        if (currentPage > 1) {
            currentPage--;
            fetchSongs();
        }
    });
    
    document.getElementById('nextPage').addEventListener('click', () => {
        currentPage++;
        fetchSongs();
    });

    // Audio Recognition Logic
    function startRecording() {
        if (recordBtn.classList.contains('recording')) return;
        
        recordBtn.classList.add('recording');
        let secondsLeft = 10;
        statusText.textContent = `Recording (${secondsLeft}s)...`;
        resultCard.classList.add('hidden');
        
        // Timer to update text every second
        const timerInterval = setInterval(() => {
            secondsLeft--;
            if (secondsLeft > 0) {
                statusText.textContent = `Recording (${secondsLeft}s)...`;
            } else {
                clearInterval(timerInterval);
                if (recordBtn.classList.contains('recording')) {
                    statusText.textContent = 'Searching your song...';
                }
            }
        }, 1000);
        
        const formData = new FormData();
        formData.append('method', 'live');
        formData.append('duration', '10');
        
        fetch('/recognize/', {
            method: 'POST',
            body: formData
        })
        .then(response => response.json())
        .then(data => {
            clearInterval(timerInterval);
            handleRecognitionResult(data);
        })
        .catch(err => {
            clearInterval(timerInterval);
            statusText.textContent = 'Error: ' + err.message;
            recordBtn.classList.remove('recording');
        });
    }
    
    function handleFileUpload(e) {
        const file = e.target.files[0];
        if (!file) return;
        
        statusText.textContent = 'Processing upload...';
        resultCard.classList.add('hidden');
        
        const formData = new FormData();
        formData.append('method', 'upload');
        formData.append('audio_file', file);
        
        fetch('/recognize/', {
            method: 'POST',
            body: formData
        })
        .then(response => response.json())
        .then(handleRecognitionResult)
        .catch(err => {
            statusText.textContent = 'Error: ' + err.message;
        });
        
        // Reset input
        e.target.value = '';
    }
    
    function handleRecognitionResult(data) {
        recordBtn.classList.remove('recording');
        
        if (data.status === 'success' && data.matching_songs && data.matching_songs.length > 0) {
            const topMatch = data.matching_songs[0];
            statusText.textContent = 'Match found!';
            
            document.getElementById('resultTitle').textContent = topMatch.title;
            document.getElementById('resultArtist').textContent = topMatch.artist;
            
            // Confidence comes as a float or percentage depending on backend
            // search.py logic seems to give float or high numbers, handle carefully
            const confVal = topMatch.confidence * 100; // if it's 0-1
            const confStr = confVal.toFixed(1) + '%';
            
            document.getElementById('resultConfidence').textContent = confStr + ' match';
            document.getElementById('confidenceFill').style.width = Math.min(confVal, 100) + '%';
            
            resultCard.classList.remove('hidden');
        } else {
            statusText.textContent = 'No matches found in database.';
        }
    }
    
    // Song Library Logic
    function fetchSongs() {
        const url = `/api/songs/?page=${currentPage}&page_size=${pageSize}&search=${encodeURIComponent(currentSearch)}`;
        
        fetch(url)
            .then(res => res.json())
            .then(data => {
                if (data.success) {
                    renderSongGrid(data.songs);
                    updatePagination(data.page, data.total_pages);
                } else {
                    console.error('Failed to fetch songs:', data.error);
                }
            })
            .catch(console.error);
    }
    
    function renderSongGrid(songs) {
        songGrid.innerHTML = '';
        if (songs.length === 0) {
            songGrid.innerHTML = '<div style="grid-column: 1/-1; text-align: center; color: var(--text-muted);">No songs found.</div>';
            return;
        }
        
        songs.forEach(song => {
            const card = document.createElement('a');
            card.href = `/visualize/?id=${song.id}`;
            card.className = 'song-card';
            
            const minutes = Math.floor(song.duration / 60);
            const seconds = Math.floor(song.duration % 60).toString().padStart(2, '0');
            
            card.innerHTML = `
                <div class="song-title">${escapeHTML(song.title)}</div>
                <div class="song-artist">${escapeHTML(song.artist)}</div>
                <div class="song-meta">
                    <span>${minutes}:${seconds}</span>
                    <span>${song.fingerprint_count || 0} prints</span>
                </div>
            `;
            songGrid.appendChild(card);
        });
    }
    
    function updatePagination(page, totalPages) {
        document.getElementById('pageInfo').textContent = `Page ${page} of ${totalPages || 1}`;
        document.getElementById('prevPage').disabled = page <= 1;
        document.getElementById('nextPage').disabled = page >= totalPages || totalPages === 0;
    }
    
    // Utils
    function debounce(func, wait) {
        let timeout;
        return function(...args) {
            clearTimeout(timeout);
            timeout = setTimeout(() => func.apply(this, args), wait);
        };
    }
    
    function escapeHTML(str) {
        if (!str) return 'Unknown';
        return str.replace(/[&<>'"]/g, 
            tag => ({
                '&': '&amp;',
                '<': '&lt;',
                '>': '&gt;',
                "'": '&#39;',
                '"': '&quot;'
            }[tag] || tag)
        );
    }
});