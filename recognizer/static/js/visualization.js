document.addEventListener('DOMContentLoaded', () => {
    // Check if we are loading a specific DB song
    const urlParams = new URLSearchParams(window.location.search);
    const dbSongId = urlParams.get('id');
    
    const analyzeUpload = document.getElementById('analyzeUpload');
    const loadingIndicator = document.getElementById('loadingIndicator');
    
    // UI Wrappers
    const uploadControls = document.getElementById('uploadControls');
    const statsPanel = document.getElementById('statsPanel');
    const densityWrapper = document.getElementById('densityWrapper');
    const spectrogramWrapper = document.getElementById('spectrogramWrapper');
    const constellationWrapper = document.getElementById('constellationWrapper');
    
    // State
    let visData = null;
    let isLogScale = false;
    let showConnections = true;
    
    // Initialize
    if (dbSongId) {
        // DB Mode
        document.getElementById('pageTitle').textContent = 'Database Song Analysis';
        document.getElementById('pageSubtitle').textContent = 'Viewing stored metadata and fingerprint density.';
        fetchDbSongData(dbSongId);
    } else {
        // Upload Mode
    }
    
    // Event Listeners
    if (analyzeUpload) {
        analyzeUpload.addEventListener('change', handleUpload);
    }
    
    document.getElementById('toggleLogBtn')?.addEventListener('click', () => {
        isLogScale = !isLogScale;
        renderSpectrogram();
    });
    
    document.getElementById('toggleConnectionsBtn')?.addEventListener('click', () => {
        showConnections = !showConnections;
        renderConstellation();
    });
    
    function handleUpload(e) {
        const file = e.target.files[0];
        if (!file) return;
        
        loadingIndicator.style.display = 'block';
        
        // Hide all plots while loading
        statsPanel.style.display = 'none';
        densityWrapper.style.display = 'none';
        spectrogramWrapper.style.display = 'none';
        constellationWrapper.style.display = 'none';
        
        const formData = new FormData();
        formData.append('audio_file', file);
        
        fetch('/visualize-audio/', {
            method: 'POST',
            body: formData
        })
        .then(res => res.json())
        .then(data => {
            loadingIndicator.style.display = 'none';
            if (data.success) {
                visData = data.data;
                updateStats(visData);
                
                statsPanel.style.display = 'block';
                spectrogramWrapper.style.display = 'block';
                constellationWrapper.style.display = 'block';
                
                renderSpectrogram();
                renderConstellation();
            } else {
                alert('Analysis failed: ' + data.error);
            }
        })
        .catch(err => {
            loadingIndicator.style.display = 'none';
            alert('Error: ' + err.message);
        });
    }
    
    function fetchDbSongData(id) {
        fetch(`/visualize-db-song/${id}/`)
            .then(res => res.json())
            .then(data => {
                if (data.success) {
                    visData = data.data;
                    updateStats(visData);
                    
                    statsPanel.style.display = 'block';
                    densityWrapper.style.display = 'block';
                    
                    renderDensityTimeline();
                } else {
                    alert('Failed to fetch DB song: ' + data.error);
                }
            })
            .catch(err => alert('Error: ' + err.message));
    }
    
    function updateStats(data) {
        const meta = data.metadata || {};
        const info = data.audio_info || {};
        
        document.getElementById('statTitle').textContent = meta.title || 'Unknown';
        document.getElementById('statArtist').textContent = meta.artist || 'Unknown';
        document.getElementById('statAlbum').textContent = meta.album || 'Unknown';
        
        if (info.duration) {
            const minutes = Math.floor(info.duration / 60);
            const seconds = Math.floor(info.duration % 60).toString().padStart(2, '0');
            document.getElementById('statDuration').textContent = `${minutes}:${seconds}`;
        }
        
        document.getElementById('statTempo').textContent = meta.tempo ? meta.tempo.toFixed(1) : '-';
        document.getElementById('statCentroid').textContent = meta.spectral_centroid ? meta.spectral_centroid.toFixed(0) + ' Hz' : '-';
        document.getElementById('statSampleRate').textContent = info.sample_rate ? info.sample_rate + ' Hz' : '-';
        
        // Fingerprints count is in stats object for DB mode, or metadata for upload mode
        // Note: For DB mode, we added total_fingerprints to metadata in the backend fix
        document.getElementById('statFingerprints').textContent = meta.total_fingerprints || meta.num_fingerprints || '-';
    }
    
    function renderDensityTimeline() {
        if (!visData || !visData.density_timeline) return;
        
        const timeline = visData.density_timeline;
        
        const trace = {
            x: timeline.x,
            y: timeline.y,
            type: 'bar',
            marker: {
                color: '#8b5cf6',
                opacity: 0.8
            }
        };
        
        const layout = {
            plot_bgcolor: 'rgba(0,0,0,0)',
            paper_bgcolor: 'rgba(0,0,0,0)',
            font: { color: '#94a3b8' },
            xaxis: {
                title: 'Time (seconds)',
                gridcolor: 'rgba(255,255,255,0.1)'
            },
            yaxis: {
                title: 'Fingerprints per 0.5s',
                gridcolor: 'rgba(255,255,255,0.1)'
            },
            margin: { l: 50, r: 20, t: 30, b: 50 }
        };
        
        Plotly.newPlot('densityPlot', [trace], layout, {responsive: true});
    }
    
    function renderSpectrogram() {
        if (!visData || !visData.spectrogram) return;
        
        const spectData = visData.spectrogram;
        let zValues = spectData.values;
        
        if (isLogScale) {
            zValues = zValues.map(row => row.map(val => Math.log10(Math.pow(10, val/10) + 1e-6)));
        }
        
        const data = [{
            z: zValues,
            x: spectData.time_points,
            y: spectData.freq_points,
            type: 'heatmap',
            colorscale: 'Viridis',
            zsmooth: 'best',
            colorbar: {
                title: isLogScale ? 'Log Mag' : 'dB',
                titleside: 'right',
                tickfont: { color: '#94a3b8' },
                titlefont: { color: '#94a3b8' }
            }
        }];
        
        const layout = {
            plot_bgcolor: 'rgba(0,0,0,0)',
            paper_bgcolor: 'rgba(0,0,0,0)',
            font: { color: '#94a3b8' },
            xaxis: {
                title: 'Time (s)',
                gridcolor: 'rgba(255,255,255,0.1)'
            },
            yaxis: {
                title: 'Frequency (Hz)',
                type: 'log',
                gridcolor: 'rgba(255,255,255,0.1)'
            },
            margin: { l: 60, r: 20, t: 30, b: 50 }
        };
        
        Plotly.react('spectrogramPlot', data, layout, {responsive: true});
    }
    
    function renderConstellation() {
        if (!visData || !visData.constellation_map) return;
        
        const constData = visData.constellation_map;
        const traces = [];
        
        // Connections (lines)
        if (showConnections && visData.connections) {
            const connectionsX = [];
            const connectionsY = [];
            
            visData.connections.forEach(conn => {
                connectionsX.push(conn.x1, conn.x2, null);
                connectionsY.push(conn.y1, conn.y2, null);
            });
            
            traces.push({
                x: connectionsX,
                y: connectionsY,
                mode: 'lines',
                type: 'scatter',
                line: { color: 'rgba(255, 255, 255, 0.1)', width: 1 },
                hoverinfo: 'none',
                name: 'Connections'
            });
        }
        
        // Points
        traces.push({
            x: constData.x,
            y: constData.y,
            mode: 'markers',
            type: 'scatter',
            marker: {
                size: 5,
                color: constData.y,
                colorscale: 'Plasma',
                opacity: 0.8
            },
            name: 'Peaks'
        });
        
        const layout = {
            plot_bgcolor: 'rgba(0,0,0,0)',
            paper_bgcolor: 'rgba(0,0,0,0)',
            font: { color: '#94a3b8' },
            xaxis: { 
                title: 'Time (s)',
                gridcolor: 'rgba(255,255,255,0.1)'
            },
            yaxis: { 
                title: 'Frequency (Hz)',
                type: 'log',
                gridcolor: 'rgba(255,255,255,0.1)'
            },
            showlegend: false,
            margin: { l: 60, r: 20, t: 30, b: 50 }
        };
        
        Plotly.react('constellationPlot', traces, layout, {responsive: true});
    }
});