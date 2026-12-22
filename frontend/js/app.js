/**
 * Faculty Selection Portal - Web Application Logic
 */

const API_BASE = (window.location.protocol === 'file:')
    ? `http://localhost:8000/api`
    : "/api";

// State
let currentSessionId = null;
let currentCandidates = [];
let statusPollInterval = null;
let uploadMode = 'zip'; // 'zip' | 'files'
let selectedIndividualFiles = [];

// DOM Views
const views = {
    dashboard: document.getElementById('page-dashboard'),
    createSession: document.getElementById('page-create-session'),
    processing: document.getElementById('page-processing'),
    results: document.getElementById('page-results')
};

// Initialize Application
document.addEventListener('DOMContentLoaded', () => {
    if (window.location.protocol === 'file:') {
        showToast("Accessing via file://. For best performance, use http://localhost:8000", "info");
    }
    setupNavigation();
    setupWeightSliders();
    setupUploadDropzone();
    setupFormSubmission();
    setupFilters();
    loadDashboardSessions();
});

// View Switching & Sidebar Highlighting
function switchView(targetView) {
    Object.keys(views).forEach(key => {
        if (views[key]) {
            if (key === targetView) {
                views[key].classList.add('active');
            } else {
                views[key].classList.remove('active');
            }
        }
    });

    // Sidebar Active Item
    document.querySelectorAll('.nav-item').forEach(btn => {
        if (btn.getAttribute('data-view') === targetView) {
            btn.classList.add('active');
        } else {
            btn.classList.remove('active');
        }
    });

    if (targetView === 'dashboard') {
        loadDashboardSessions();
    }
}

function setupNavigation() {
    const btnBrand = document.getElementById('btn-brand');
    if (btnBrand) {
        btnBrand.addEventListener('click', (e) => {
            e.preventDefault();
            switchView('dashboard');
        });
    }

    // Sidebar items
    document.querySelectorAll('.nav-item').forEach(btn => {
        btn.addEventListener('click', () => {
            const v = btn.getAttribute('data-view');
            if (v) switchView(v);
        });
    });

    const btnCreate = document.getElementById('btn-create-session');
    if (btnCreate) btnCreate.addEventListener('click', () => switchView('createSession'));

    const btnCancel = document.getElementById('btn-cancel-create');
    if (btnCancel) btnCancel.addEventListener('click', () => switchView('dashboard'));

    const cancelBottom = document.getElementById('btn-cancel-create-bottom');
    if (cancelBottom) cancelBottom.addEventListener('click', () => switchView('dashboard'));

    const btnRefreshData = document.getElementById('btn-refresh-data');
    if (btnRefreshData) btnRefreshData.addEventListener('click', () => loadDashboardSessions());

    const btnRefreshSessions = document.getElementById('btn-refresh-sessions');
    if (btnRefreshSessions) btnRefreshSessions.addEventListener('click', () => loadDashboardSessions());
    
    const clearBtn = document.getElementById('btn-clear-all-data');
    if (clearBtn) {
        clearBtn.addEventListener('click', () => clearAllSessions());
    }

    const btnBackDash = document.getElementById('btn-back-dashboard');
    if (btnBackDash) btnBackDash.addEventListener('click', () => switchView('dashboard'));

    const btnCloseModal = document.getElementById('btn-close-modal');
    if (btnCloseModal) btnCloseModal.addEventListener('click', closeModal);

    const btnCloseModalFooter = document.getElementById('btn-close-modal-footer');
    if (btnCloseModalFooter) btnCloseModalFooter.addEventListener('click', closeModal);

    // Flagged Resumes Modal Controls
    const btnViewFailed = document.getElementById('btn-view-failed');
    if (btnViewFailed) btnViewFailed.addEventListener('click', openFailedCandidatesModal);

    const btnDownloadReport = document.getElementById('btn-download-report');
    if (btnDownloadReport) btnDownloadReport.addEventListener('click', downloadSessionReport);

    const btnCloseFailedModal = document.getElementById('btn-close-failed-modal');
    if (btnCloseFailedModal) btnCloseFailedModal.addEventListener('click', closeFailedModal);

    const btnCloseFailedModalFooter = document.getElementById('btn-close-failed-modal-footer');
    if (btnCloseFailedModalFooter) btnCloseFailedModalFooter.addEventListener('click', closeFailedModal);
}

// --------------------------------------------------------------------------
// 1. DASHBOARD / SELECTION SESSIONS LIST
// --------------------------------------------------------------------------
async function loadDashboardSessions() {
    const tbody = document.getElementById('tbody-sessions');
    try {
        const res = await fetch(`${API_BASE}/sessions`);
        if (!res.ok) throw new Error(`Server returned HTTP ${res.status}`);
        const sessions = await res.json();

        renderDashboardSessions(sessions);
    } catch (err) {
        console.error("Error loading selection sessions:", err);
        if (tbody) {
            tbody.innerHTML = `
                <tr>
                    <td colspan="10" class="text-center py-8 text-muted">
                        <i class="fa-solid fa-triangle-exclamation fa-2x text-danger mb-2"></i>
                        <p class="font-semibold text-danger">Unable to load selection sessions</p>
                        <p class="text-xs mb-3">${escapeHtml(err.message)}</p>
                        <button class="btn btn-secondary btn-sm" onclick="loadDashboardSessions()">
                            <i class="fa-solid fa-rotate"></i> Retry
                        </button>
                    </td>
                </tr>`;
        }
        showToast("Error loading faculty selection sessions: " + err.message, "error");
    }
}

function renderDashboardSessions(sessions) {
    const tbody = document.getElementById('tbody-sessions');
    tbody.innerHTML = '';

    let totalResumes = 0;
    let totalShortlisted = 0;

    document.getElementById('stat-sessions-count').textContent = sessions.length;

    if (sessions.length === 0) {
        tbody.innerHTML = `
            <tr>
                <td colspan="10" class="text-center py-8 text-muted">
                    <i class="fa-solid fa-folder-open fa-2x mb-2 text-muted"></i>
                    <p class="font-semibold">No selection sessions found.</p>
                    <p class="text-xs">Click "New Selection Session" above to start candidate evaluation.</p>
                </td>
            </tr>`;
        document.getElementById('stat-resumes-count').textContent = '0';
        document.getElementById('stat-shortlisted-count').textContent = '0';
        return;
    }

    sessions.forEach(s => {
        totalResumes += s.processed_candidates || 0;
        totalShortlisted += s.shortlisted_candidates || 0;

        const dateStr = s.created_at ? new Date(s.created_at).toLocaleDateString() : 'N/A';
        
        let statusBadge = `<span class="badge badge-eligible">${s.processing_status}</span>`;
        if (s.processing_status === 'COMPLETED') {
            statusBadge = `<span class="badge badge-completed"><i class="fa-solid fa-check"></i> Completed</span>`;
        } else if (s.processing_status === 'PROCESSING') {
            statusBadge = `<span class="badge badge-processing"><i class="fa-solid fa-spinner fa-spin"></i> Processing</span>`;
        } else if (s.processing_status === 'FAILED') {
            statusBadge = `<span class="badge badge-failed"><i class="fa-solid fa-xmark"></i> Failed</span>`;
        }

        const tr = document.createElement('tr');
        tr.innerHTML = `
            <td><strong>${s.session_id}</strong></td>
            <td><strong style="color: var(--navy-deep);">${escapeHtml(s.job_title)}</strong></td>
            <td>${escapeHtml(s.required_degree)}</td>
            <td>${s.minimum_experience} yrs</td>
            <td>${s.top_n}</td>
            <td>${s.total_candidates || 0}</td>
            <td><strong class="text-primary">${s.shortlisted_candidates || 0}</strong></td>
            <td>${statusBadge}</td>
            <td>${dateStr}</td>
            <td>
                <div style="display: flex; gap: 0.35rem; align-items: center;">
                    <button class="btn btn-secondary btn-sm" onclick="openSessionResults('${s.session_id}')" title="View Candidate Results">
                        <i class="fa-solid fa-eye"></i> View Results
                    </button>
                    <button class="btn btn-danger btn-sm" onclick="deleteSingleSession('${s.session_id}')" title="Delete Session">
                        <i class="fa-solid fa-trash"></i>
                    </button>
                </div>
            </td>
        `;
        tbody.appendChild(tr);
    });

    document.getElementById('stat-resumes-count').textContent = totalResumes;
    document.getElementById('stat-shortlisted-count').textContent = totalShortlisted;
}

async function deleteSingleSession(sessionId) {
    if (!confirm(`Are you sure you want to delete session ${sessionId}? This will remove all candidate files and evaluation results.`)) {
        return;
    }
    try {
        const res = await fetch(`${API_BASE}/sessions/${sessionId}`, { method: 'DELETE' });
        if (!res.ok) throw new Error("Failed to delete session");
        showToast(`Session ${sessionId} deleted successfully`, "success");
        loadDashboardSessions();
    } catch (err) {
        showToast("Error deleting session: " + err.message, "error");
    }
}

async function clearAllSessions() {
    if (!confirm("Are you sure you want to clear ALL selection sessions and candidate data? This action cannot be undone.")) {
        return;
    }
    try {
        const res = await fetch(`${API_BASE}/sessions/clear`, { method: 'DELETE' });
        if (!res.ok) throw new Error("Failed to clear data");
        showToast("All selection sessions cleared successfully", "success");
        loadDashboardSessions();
    } catch (err) {
        showToast("Error clearing data: " + err.message, "error");
    }
}

window.deleteSingleSession = deleteSingleSession;
window.clearAllSessions = clearAllSessions;
window.openSessionResults = openSessionResults;
window.openCandidateModal = openCandidateModal;
window.loadDashboardSessions = loadDashboardSessions;
window.switchView = switchView;

// --------------------------------------------------------------------------
// 2. CREATE SESSION & WEIGHTS LOGIC
// --------------------------------------------------------------------------
function setupWeightSliders() {
    const sEdu = document.getElementById('weight_education');
    const sPub = document.getElementById('weight_publication');
    const sAcad = document.getElementById('weight_academic');
    const sInd = document.getElementById('weight_industry');

    const updateWeights = () => {
        document.getElementById('weight-edu-val').textContent = `${sEdu.value}%`;
        document.getElementById('weight-pub-val').textContent = `${sPub.value}%`;
        document.getElementById('weight-acad-val').textContent = `${sAcad.value}%`;
        document.getElementById('weight-ind-val').textContent = `${sInd.value}%`;

        const total = parseInt(sEdu.value) + parseInt(sPub.value) + parseInt(sAcad.value) + parseInt(sInd.value);
        const badge = document.getElementById('weight-total-indicator');
        badge.textContent = `Total: ${total}%`;
        if (total === 100) {
            badge.className = 'badge badge-completed';
        } else {
            badge.className = 'badge badge-failed';
        }
    };

    [sEdu, sPub, sAcad, sInd].forEach(s => s.addEventListener('input', updateWeights));
}

function setupUploadDropzone() {
    const dropzone = document.getElementById('upload-dropzone');
    const zipInput = document.getElementById('zip_file_input');
    const filesInput = document.getElementById('individual_files_input');
    const browseBtn = document.getElementById('btn-browse-file');
    const fileNameDiv = document.getElementById('selected-file-name');
    const filesListDiv = document.getElementById('selected-files-list');
    const titleEl = document.getElementById('upload-dropzone-title');
    const subtitleEl = document.getElementById('upload-dropzone-subtitle');
    const modeTabs = document.querySelectorAll('.upload-mode-tab');

    const ALLOWED_EXTS = ['.pdf', '.docx', '.txt'];

    const renderIndividualFiles = () => {
        if (!filesListDiv) return;
        if (uploadMode !== 'files' || selectedIndividualFiles.length === 0) {
            filesListDiv.innerHTML = '';
            filesListDiv.classList.add('hidden');
            return;
        }
        filesListDiv.classList.remove('hidden');
        filesListDiv.innerHTML = selectedIndividualFiles.map((f, idx) => `
            <div class="selected-file-item">
                <span><i class="fa-solid fa-file-lines text-primary"></i> <strong>${f.name}</strong> <span class="text-muted">(${(f.size / 1024).toFixed(1)} KB)</span></span>
                <button type="button" class="selected-file-remove" data-remove-idx="${idx}" title="Remove file">
                    <i class="fa-solid fa-xmark"></i>
                </button>
            </div>
        `).join('');

        filesListDiv.querySelectorAll('.selected-file-remove').forEach(btn => {
            btn.addEventListener('click', () => {
                const idx = parseInt(btn.getAttribute('data-remove-idx'));
                selectedIndividualFiles.splice(idx, 1);
                renderIndividualFiles();
                updateSelectionSummary();
            });
        });
    };

    const updateSelectionSummary = () => {
        if (uploadMode === 'zip') {
            if (zipInput.files && zipInput.files.length > 0) {
                fileNameDiv.textContent = `Selected Archive: ${zipInput.files[0].name} (${(zipInput.files[0].size / 1024 / 1024).toFixed(2)} MB)`;
                fileNameDiv.classList.remove('hidden');
            } else {
                fileNameDiv.classList.add('hidden');
            }
        } else {
            if (selectedIndividualFiles.length > 0) {
                const totalKB = selectedIndividualFiles.reduce((acc, f) => acc + f.size, 0) / 1024;
                fileNameDiv.textContent = `Selected ${selectedIndividualFiles.length} resume file(s) (${(totalKB / 1024).toFixed(2)} MB total)`;
                fileNameDiv.classList.remove('hidden');
            } else {
                fileNameDiv.classList.add('hidden');
            }
        }
    };

    const addIndividualFiles = (fileList) => {
        let skippedDuplicates = 0;
        let skippedInvalid = 0;

        Array.from(fileList).forEach(file => {
            const lowerName = file.name.toLowerCase();
            const hasValidExt = ALLOWED_EXTS.some(ext => lowerName.endsWith(ext));
            if (!hasValidExt || file.size === 0) {
                skippedInvalid++;
                return;
            }
            const isDup = selectedIndividualFiles.some(
                existing => existing.name === file.name && existing.size === file.size && existing.lastModified === file.lastModified
            );
            if (isDup) {
                skippedDuplicates++;
                return;
            }
            selectedIndividualFiles.push(file);
        });

        if (skippedInvalid > 0) {
            showToast(`${skippedInvalid} file(s) skipped (only non-empty .pdf, .docx, .txt supported)`, "error");
        }
        if (skippedDuplicates > 0) {
            showToast(`${skippedDuplicates} duplicate file(s) skipped`, "info");
        }
        renderIndividualFiles();
        updateSelectionSummary();
    };

    const setUploadMode = (mode) => {
        uploadMode = mode;
        modeTabs.forEach(tab => {
            tab.classList.toggle('active', tab.getAttribute('data-upload-mode') === mode);
        });
        if (mode === 'zip') {
            titleEl.textContent = 'Drag & drop candidate resumes ZIP archive here';
            subtitleEl.textContent = 'Supports .ZIP archive containing PDF, DOCX, or TXT resumes';
        } else {
            titleEl.textContent = 'Drag & drop single or multiple resume files here';
            subtitleEl.textContent = 'Supports .PDF, .DOCX, or .TXT files (select 1 or more)';
        }
        renderIndividualFiles();
        updateSelectionSummary();
    };

    modeTabs.forEach(tab => {
        tab.addEventListener('click', () => setUploadMode(tab.getAttribute('data-upload-mode')));
    });

    const openPicker = () => {
        if (uploadMode === 'zip') {
            zipInput.click();
        } else {
            filesInput.click();
        }
    };

    browseBtn.addEventListener('click', openPicker);
    dropzone.addEventListener('click', (e) => {
        if (e.target !== browseBtn && !browseBtn.contains(e.target)) openPicker();
    });

    zipInput.addEventListener('change', () => {
        if (zipInput.files.length > 0 && !zipInput.files[0].name.toLowerCase().endsWith('.zip')) {
            showToast("Please select a valid .zip archive", "error");
            zipInput.value = '';
        }
        updateSelectionSummary();
    });

    filesInput.addEventListener('change', () => {
        if (filesInput.files.length > 0) {
            addIndividualFiles(filesInput.files);
            filesInput.value = '';
        }
    });

    ['dragenter', 'dragover'].forEach(eventName => {
        dropzone.addEventListener(eventName, (e) => {
            e.preventDefault();
            dropzone.classList.add('dragover');
        });
    });

    ['dragleave', 'drop'].forEach(eventName => {
        dropzone.addEventListener(eventName, (e) => {
            e.preventDefault();
            dropzone.classList.remove('dragover');
        });
    });

    dropzone.addEventListener('drop', (e) => {
        const dt = e.dataTransfer;
        if (!dt.files || dt.files.length === 0) return;
        if (uploadMode === 'zip') {
            if (!dt.files[0].name.toLowerCase().endsWith('.zip')) {
                showToast("ZIP mode requires a .zip file (switch to Individual Resumes for PDF/DOCX/TXT)", "error");
                return;
            }
            zipInput.files = dt.files;
            updateSelectionSummary();
        } else {
            addIndividualFiles(dt.files);
        }
    });
}

function uploadFormDataWithProgress(url, formData, onProgress) {
    return new Promise((resolve, reject) => {
        const xhr = new XMLHttpRequest();
        xhr.open('POST', url, true);
        xhr.upload.onprogress = (e) => {
            if (e.lengthComputable && typeof onProgress === 'function') {
                onProgress(Math.round((e.loaded / e.total) * 100));
            }
        };
        xhr.onload = () => {
            let data = {};
            try { data = JSON.parse(xhr.responseText || '{}'); } catch (_) {}
            if (xhr.status >= 200 && xhr.status < 300) {
                resolve(data);
            } else {
                reject(new Error(data.detail || `Upload failed (${xhr.status})`));
            }
        };
        xhr.onerror = () => reject(new Error("Network error during file upload"));
        xhr.send(formData);
    });
}

function setupFormSubmission() {
    const form = document.getElementById('form-create-session');
    form.addEventListener('submit', async (e) => {
        e.preventDefault();

        const sEdu = parseInt(document.getElementById('weight_education').value);
        const sPub = parseInt(document.getElementById('weight_publication').value);
        const sAcad = parseInt(document.getElementById('weight_academic').value);
        const sInd = parseInt(document.getElementById('weight_industry').value);

        if (sEdu + sPub + sAcad + sInd !== 100) {
            showToast("Scoring weights must sum to exactly 100%", "error");
            return;
        }

        const zipInput = document.getElementById('zip_file_input');
        if (uploadMode === 'zip' && (!zipInput.files || zipInput.files.length === 0)) {
            showToast("Please select a ZIP file containing candidate resumes", "error");
            return;
        }
        if (uploadMode === 'files' && selectedIndividualFiles.length === 0) {
            showToast("Please select at least one resume file (.pdf, .docx, or .txt)", "error");
            return;
        }

        const btnSubmit = document.getElementById('btn-submit-session');
        const progressWrap = document.getElementById('upload-progress-wrap');
        const progressFill = document.getElementById('upload-progress-fill');
        const progressPct = document.getElementById('upload-progress-pct');
        const progressLabel = document.getElementById('upload-progress-label');

        btnSubmit.disabled = true;
        btnSubmit.innerHTML = `<i class="fa-solid fa-spinner fa-spin"></i> Creating Session & Uploading...`;

        try {
            // 1. Create Session
            const sessionPayload = {
                job_title: document.getElementById('job_title').value,
                job_description: document.getElementById('job_description').value,
                required_degree: document.getElementById('required_degree').value,
                required_specialization: document.getElementById('required_specialization').value,
                minimum_experience: parseFloat(document.getElementById('minimum_experience').value),
                minimum_publications: parseInt(document.getElementById('minimum_publications').value),
                publication_window_years: parseInt(document.getElementById('publication_window_years').value),
                top_n: parseInt(document.getElementById('top_n').value),
                scoring_weights: {
                    education: sEdu / 100.0,
                    publication: sPub / 100.0,
                    academic_experience: sAcad / 100.0,
                    industry_experience: sInd / 100.0
                }
            };

            const createRes = await fetch(`${API_BASE}/sessions`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(sessionPayload)
            });
            if (!createRes.ok) {
                const errData = await createRes.json().catch(() => ({}));
                throw new Error(errData.detail || `Session creation failed (${createRes.status})`);
            }
            const sessionData = await createRes.json();
            currentSessionId = sessionData.session_id;

            // 2. Upload Resumes (ZIP or Individual Files) with Upload Progress
            const formData = new FormData();
            let uploadUrl = `${API_BASE}/sessions/${currentSessionId}/upload`;
            if (uploadMode === 'zip') {
                formData.append('file', zipInput.files[0]);
                progressLabel.textContent = `Uploading ${zipInput.files[0].name}...`;
            } else {
                uploadUrl = `${API_BASE}/sessions/${currentSessionId}/upload_files`;
                selectedIndividualFiles.forEach(file => formData.append('files', file));
                progressLabel.textContent = `Uploading ${selectedIndividualFiles.length} resume file(s)...`;
            }

            if (progressWrap) {
                progressWrap.classList.remove('hidden');
                progressFill.style.width = '0%';
                progressPct.textContent = '0%';
            }

            await uploadFormDataWithProgress(uploadUrl, formData, (pct) => {
                if (progressWrap) {
                    progressFill.style.width = `${pct}%`;
                    progressPct.textContent = `${pct}%`;
                }
            });

            // 3. Trigger Start Processing
            const startRes = await fetch(`${API_BASE}/sessions/${currentSessionId}/start`, {
                method: 'POST'
            });
            if (!startRes.ok) {
                const errData = await startRes.json().catch(() => ({}));
                throw new Error(errData.detail || "Failed to start processing job");
            }

            showToast(`Session ${currentSessionId} created! Processing started.`, "success");
            btnSubmit.disabled = false;
            btnSubmit.innerHTML = `<i class="fa-solid fa-play"></i> Create Selection Session & Start Processing`;
            if (progressWrap) progressWrap.classList.add('hidden');
            selectedIndividualFiles = [];
            zipInput.value = '';

            // Transition to Processing View
            startProcessingMonitor(currentSessionId);

        } catch (err) {
            let msg = err.message || "";
            if (window.location.protocol === 'file:' && (msg.includes("Load failed") || msg.includes("Failed to fetch"))) {
                msg = "Browser blocked local file request. Please access the portal at http://localhost:8000";
            }
            showToast("Error creating session: " + msg, "error");
            if (progressWrap) progressWrap.classList.add('hidden');
            btnSubmit.disabled = false;
            btnSubmit.innerHTML = `<i class="fa-solid fa-play"></i> Create Selection Session & Start Processing`;
        }
    });
}

// --------------------------------------------------------------------------
// 3. PROCESSING MONITOR LOGIC
// --------------------------------------------------------------------------
function startProcessingMonitor(sessionId) {
    currentSessionId = sessionId;
    switchView('processing');
    document.getElementById('proc-session-title').textContent = `Session ID: ${sessionId}`;
    document.getElementById('proc-action-bar').classList.add('hidden');

    if (statusPollInterval) clearInterval(statusPollInterval);

    pollProcessingStatus();
    statusPollInterval = setInterval(pollProcessingStatus, 2000);

    document.getElementById('btn-view-results').onclick = () => {
        openSessionResults(sessionId);
    };
}

async function pollProcessingStatus() {
    if (!currentSessionId) return;

    try {
        const res = await fetch(`${API_BASE}/sessions/${currentSessionId}/status`);
        if (!res.ok) return;
        const data = await res.json();

        // Update UI
        const pct = data.percentage || 0;
        document.getElementById('proc-percentage-text').textContent = `${Math.round(pct)}%`;
        document.getElementById('proc-bar-fill').style.width = `${pct}%`;
        
        document.getElementById('proc-stage-badge').textContent = data.stage || data.status;
        document.getElementById('proc-stat-total').textContent = data.total || 0;
        document.getElementById('proc-stat-processed').textContent = data.processed || 0;
        document.getElementById('proc-stat-failed').textContent = data.failed || 0;

        document.getElementById('proc-detail-msg').textContent = `Stage: ${data.stage}. Processed ${data.processed} of ${data.total} candidate resumes...`;

        if (data.status === 'COMPLETED') {
            clearInterval(statusPollInterval);
            document.getElementById('proc-detail-msg').textContent = `Processing complete! Shortlisted ${data.shortlisted} candidates out of ${data.total}.`;
            document.getElementById('proc-action-bar').classList.remove('hidden');
            showToast("Resume processing completed successfully!", "success");
        } else if (data.status === 'FAILED') {
            clearInterval(statusPollInterval);
            document.getElementById('proc-detail-msg').textContent = `Processing failed. ${data.error_message || ''}`;
            showToast("Processing job failed", "error");
        }
    } catch (err) {
        console.error("Status polling error:", err);
    }
}

// --------------------------------------------------------------------------
// 4. SESSION CANDIDATES & RESULTS LOGIC
// --------------------------------------------------------------------------
async function openSessionResults(sessionId) {
    currentSessionId = sessionId;
    if (statusPollInterval) clearInterval(statusPollInterval);
    switchView('results');

    try {
        const sessionRes = await fetch(`${API_BASE}/sessions/${sessionId}`);
        if (!sessionRes.ok) throw new Error("Failed to fetch session details");
        const sessionData = await sessionRes.json();

        document.getElementById('res-session-id').textContent = sessionData.session_id;
        document.getElementById('res-job-title').textContent = sessionData.job_title;
        document.getElementById('res-session-meta').textContent = `Required Degree: ${sessionData.required_degree} in ${sessionData.required_specialization} | Min Exp: ${sessionData.minimum_experience} Yrs | Min Pubs: ${sessionData.minimum_publications} (Window: ${sessionData.publication_window_years} Yrs)`;

        loadCandidatesList();
        loadFailedCandidatesCount();
    } catch (err) {
        showToast("Error opening session results: " + err.message, "error");
    }
}

async function loadFailedCandidatesCount() {
    if (!currentSessionId) return;
    try {
        const res = await fetch(`${API_BASE}/sessions/${currentSessionId}/failed_candidates`);
        if (res.ok) {
            const data = await res.json();
            const badge = document.getElementById('failed-count-badge');
            if (badge) {
                const manual = data.manual_screening_count || 0;
                const procFailed = data.processing_failed_count || 0;
                badge.textContent = (manual > 0 || procFailed > 0)
                    ? `${manual} manual / ${procFailed} failed`
                    : (data.failed_count || 0);
            }
        }
    } catch (e) {
        console.error("Failed candidates fetch error:", e);
    }
}

async function loadCandidatesList() {
    if (!currentSessionId) return;

    const search = document.getElementById('search-candidate').value;
    const status = document.getElementById('filter-status').value;
    const sortBy = document.getElementById('sort-by').value;

    const params = new URLSearchParams();
    if (search) params.append('search', search);
    if (status) params.append('status', status);
    if (sortBy) params.append('sort_by', sortBy);

    try {
        const res = await fetch(`${API_BASE}/sessions/${currentSessionId}/candidates?${params.toString()}`);
        if (!res.ok) throw new Error("Failed to load candidates");
        const data = await res.json();

        currentCandidates = data.candidates;

        renderCandidatesTable(data.candidates);
    } catch (err) {
        showToast("Error loading candidates: " + err.message, "error");
    }
}

function renderCandidatesTable(candidates) {
    const tbody = document.getElementById('tbody-candidates');
    tbody.innerHTML = '';

    if (!candidates || candidates.length === 0) {
        tbody.innerHTML = `
            <tr>
                <td colspan="12" class="text-center py-8 text-muted">
                    <i class="fa-solid fa-user-slash fa-2x mb-2"></i>
                    <p>No candidate profiles match current filters.</p>
                </td>
            </tr>`;
        return;
    }

    candidates.forEach(cand => {
        const s = cand.shortlisting;
        const p = cand.personal_information;

        let statusBadge = `<span class="badge badge-ineligible">INELIGIBLE</span>`;
        if (s.shortlisted) {
            statusBadge = `<span class="badge badge-completed"><i class="fa-solid fa-star"></i> SHORTLISTED</span>`;
        } else if (s.eligible) {
            statusBadge = `<span class="badge badge-eligible">ELIGIBLE</span>`;
        }

        const rankDisplay = s.rank ? `#${s.rank}` : '-';

        // Extract highest degree & exp
        const highestEdu = cand.education && cand.education.length > 0 ? cand.education[0].degree : 'N/A';
        const spec = cand.education && cand.education.length > 0 ? (cand.education[0].stream || 'N/A') : 'N/A';
        
        const totalExpYears = cand.total_experience !== undefined && cand.total_experience !== null ? Number(cand.total_experience).toFixed(1) :
                              (((cand.experience?.academic || []).reduce((a, b) => a + (b.duration_years || 0), 0) +
                               ((cand.experience?.professional || cand.experience?.industry || []).reduce((a, b) => a + (b.duration_years || 0), 0))).toFixed(1));

        const pubCount = cand.publications ? cand.publications.length : 0;

        const tr = document.createElement('tr');
        tr.innerHTML = `
            <td><strong>${rankDisplay}</strong></td>
            <td>
                <div class="font-semibold" style="color: var(--navy-deep);">${escapeHtml(p.full_name || 'Candidate')}</div>
                <div class="text-xs text-muted">${escapeHtml(p.email || '')}</div>
            </td>
            <td>${escapeHtml(p.current_designation || 'N/A')}</td>
            <td><span class="badge badge-tier1">${escapeHtml(highestEdu)}</span></td>
            <td>${escapeHtml(spec)}</td>
            <td>${totalExpYears} yrs</td>
            <td>${pubCount}</td>
            <td>${(s.education_score * 100).toFixed(0)}</td>
            <td>${(s.publication_score * 100).toFixed(0)}</td>
            <td>${((s.academic_experience_score || 0) * 100).toFixed(0)}</td>
            <td>${((s.industry_experience_score || 0) * 100).toFixed(0)}</td>
            <td><strong class="text-primary font-bold">${s.final_score.toFixed(1)}</strong></td>
            <td>${statusBadge}</td>
            <td>
                <button class="btn btn-secondary btn-sm" onclick="openCandidateModal('${cand.candidate_id}')">
                    <i class="fa-solid fa-id-card"></i> Profile
                </button>
            </td>
        `;
        tbody.appendChild(tr);
    });
}

function setupFilters() {
    document.getElementById('search-candidate').addEventListener('input', debounce(loadCandidatesList, 300));
    document.getElementById('filter-status').addEventListener('change', loadCandidatesList);
    document.getElementById('sort-by').addEventListener('change', loadCandidatesList);
}

// --------------------------------------------------------------------------
// 5. CANDIDATE PROFILE MODAL
// --------------------------------------------------------------------------
function openCandidateModal(candidateId) {
    const cand = currentCandidates.find(c => c.candidate_id === candidateId);
    if (!cand) return;

    const p = cand.personal_information;
    const s = cand.shortlisting;

    document.getElementById('modal-cand-name').textContent = p.full_name || 'Candidate Profile';
    document.getElementById('modal-cand-desig').textContent = p.current_designation || 'Designation N/A';

    const badge = document.getElementById('modal-cand-status-badge');
    badge.className = 'badge ';
    if (s.shortlisted) {
        badge.classList.add('badge-completed');
        badge.innerHTML = `<i class="fa-solid fa-star"></i> SHORTLISTED`;
    } else if (s.eligible) {
        badge.classList.add('badge-eligible');
        badge.innerHTML = `ELIGIBLE`;
    } else {
        badge.classList.add('badge-failed');
        badge.innerHTML = `INELIGIBLE`;
    }

    document.getElementById('modal-cand-rank-text').textContent = s.rank ? `Ranked #${s.rank} among candidates` : `Criteria not satisfied`;
    document.getElementById('modal-cand-final-score').textContent = s.final_score.toFixed(1);

    if (document.getElementById('modal-cand-edu-score')) {
        document.getElementById('modal-cand-edu-score').textContent = (s.education_score * 100).toFixed(0);
    }
    if (document.getElementById('modal-cand-pub-score')) {
        document.getElementById('modal-cand-pub-score').textContent = (s.publication_score * 100).toFixed(0);
    }
    if (document.getElementById('modal-cand-acad-score')) {
        document.getElementById('modal-cand-acad-score').textContent = ((s.academic_experience_score || 0) * 100).toFixed(0);
    }
    if (document.getElementById('modal-cand-ind-score')) {
        document.getElementById('modal-cand-ind-score').textContent = ((s.industry_experience_score || 0) * 100).toFixed(0);
    }

    document.getElementById('modal-cand-email').textContent = p.email || 'N/A';
    document.getElementById('modal-cand-phone').textContent = p.phone || 'N/A';
    document.getElementById('modal-cand-file').textContent = cand.source_file;
    document.getElementById('modal-cand-id').textContent = cand.candidate_id;

    const reasonsUl = document.getElementById('modal-cand-reasons');
    reasonsUl.innerHTML = '';
    (s.reasons || []).forEach(r => {
        const li = document.createElement('li');
        li.textContent = r;
        reasonsUl.appendChild(li);
    });

    // Education Table
    const tbodyEdu = document.getElementById('modal-tbody-education');
    tbodyEdu.innerHTML = '';
    (cand.education || []).forEach(e => {
        const tr = document.createElement('tr');
        tr.innerHTML = `
            <td><strong>${escapeHtml(e.qualification_type || 'N/A')}</strong></td>
            <td>${escapeHtml(e.degree || 'N/A')}</td>
            <td>${escapeHtml(e.stream || 'N/A')}</td>
            <td>${escapeHtml(e.university || 'N/A')}</td>
            <td>${escapeHtml(e.year || 'N/A')}</td>
            <td>${e.institution_tier ? `<span class="badge ${e.institution_tier === 'Tier 1' ? 'badge-tier1' : 'badge-tier2'}">${escapeHtml(e.institution_tier)}</span>` : '<span class="text-muted">-</span>'}</td>
        `;
        tbodyEdu.appendChild(tr);
    });

    // Publications Table
    const tbodyPub = document.getElementById('modal-tbody-publications');
    tbodyPub.innerHTML = '';
    (cand.publications || []).forEach(pub => {
        const tr = document.createElement('tr');
        tr.innerHTML = `
            <td><span class="badge badge-eligible">${escapeHtml(pub.publication_type || 'other')}</span></td>
            <td>${escapeHtml(pub.publication_name || 'Untitled Paper')}</td>
            <td>${escapeHtml(pub.venue_name || 'N/A')}</td>
            <td>${pub.publication_year || 'N/A'}</td>
            <td><span class="badge ${pub.venue_tier === 'Tier 1' ? 'badge-tier1' : 'badge-tier2'}">${escapeHtml(pub.venue_tier || 'Tier 3')}</span></td>
        `;
        tbodyPub.appendChild(tr);
    });

    // Academic Experience (Research Fellowships / Scholars / Postdocs)
    const listAcad = document.getElementById('modal-list-academic');
    listAcad.innerHTML = '';
    const acads = (cand.experience && cand.experience.academic) || [];
    if (acads.length === 0) listAcad.innerHTML = '<p class="text-muted">No academic research fellowship experience listed.</p>';
    acads.forEach(a => {
        const div = document.createElement('div');
        div.className = 'mb-2';
        div.innerHTML = `
            <div class="font-semibold">${escapeHtml(a.role || 'Role N/A')} at ${escapeHtml(a.institution || 'Institute')}</div>
            <div class="text-xs text-muted">${a.duration_years || 0} yrs ${a.start_date || a.end_date ? `(${a.start_date || ''} - ${a.end_date || ''})` : ''} | <span class="badge badge-tier1">${a.institution_tier || 'Tier 3'}</span></div>
        `;
        listAcad.appendChild(div);
    });

    // Professional / Teaching / Industry Experience
    const listInd = document.getElementById('modal-list-industry');
    listInd.innerHTML = '';
    const inds = (cand.experience && (cand.experience.professional || cand.experience.industry)) || [];
    if (inds.length === 0) listInd.innerHTML = '<p class="text-muted">No professional/teaching experience listed.</p>';
    inds.forEach(i => {
        const div = document.createElement('div');
        div.className = 'mb-2';
        div.innerHTML = `
            <div class="font-semibold">${escapeHtml(i.role || 'Role N/A')} at ${escapeHtml(i.institution || i.organization || 'Organization')}</div>
            <div class="text-xs text-muted">${i.duration_years || 0} yrs ${i.start_date || i.end_date ? `(${i.start_date || ''} - ${i.end_date || ''})` : ''} ${i.location ? '| ' + escapeHtml(i.location) : ''} | <span class="badge badge-tier1">${i.institution_tier || 'Tier 3'}</span></div>
        `;
        listInd.appendChild(div);
    });

    document.getElementById('modal-candidate').classList.remove('hidden');
}

function closeModal() {
    document.getElementById('modal-candidate').classList.add('hidden');
}

// --------------------------------------------------------------------------
// 6. FLAGGED RESUMES MODAL (FACULTY REVIEW CONSOLE)
// --------------------------------------------------------------------------
async function openFailedCandidatesModal() {
    if (!currentSessionId) return;

    try {
        const res = await fetch(`${API_BASE}/sessions/${currentSessionId}/failed_candidates`);
        if (!res.ok) throw new Error("Failed to fetch failed candidate logs");
        const data = await res.json();

        const container = document.getElementById('failed-candidates-list');
        container.innerHTML = '';

        if (!data.failed_candidates || data.failed_candidates.length === 0) {
            container.innerHTML = `
                <div class="text-center py-8 text-muted">
                    <i class="fa-solid fa-circle-check fa-2x text-emerald mb-2"></i>
                    <p class="font-semibold">No Flagged / Failed Resumes</p>
                    <p class="text-xs">All candidate resumes in this session were processed cleanly.</p>
                </div>`;
        } else {
            data.failed_candidates.forEach(f => {
                const isManual = f.error && (f.error.toLowerCase().includes('manual screening required') || f.error.includes('25,000'));
                const item = document.createElement('div');
                item.className = 'card-inner mb-3';
                item.style.borderColor = isManual ? 'var(--amber-border, #f59e0b)' : 'var(--rose-border)';
                item.innerHTML = `
                    <div class="flex justify-between items-center mb-2">
                        <div>
                            <strong class="${isManual ? 'text-warning' : 'text-danger'} font-semibold"><i class="fa-solid ${isManual ? 'fa-user-check' : 'fa-file-excel'}"></i> ${escapeHtml(f.filename)}</strong>
                            <span class="text-xs text-muted ml-2">ID: ${f.candidate_id}</span>
                        </div>
                        <span class="badge ${isManual ? 'badge-tier2' : 'badge-failed'}">${isManual ? 'MANUAL SCREENING REQUIRED' : 'EXTRACTION ERROR'}</span>
                    </div>
                    <div class="text-xs ${isManual ? 'text-muted' : 'text-danger'} mb-2"><strong>Reason / Log:</strong> ${escapeHtml(f.error)}</div>
                    <div class="text-xs font-semibold mb-1 text-muted">Raw Extracted Resume Text (Faculty Review):</div>
                    <div class="raw-code-box">${escapeHtml(f.raw_text)}</div>
                `;
                container.appendChild(item);
            });
        }

        document.getElementById('modal-failed-candidates').classList.remove('hidden');
    } catch (err) {
        showToast("Error loading failed candidates: " + err.message, "error");
    }
}

function closeFailedModal() {
    document.getElementById('modal-failed-candidates').classList.add('hidden');
}

function downloadSessionReport() {
    if (!currentSessionId) return;
    window.location.href = `${API_BASE}/sessions/${currentSessionId}/report?format=csv`;
}

// --------------------------------------------------------------------------
// HELPER FUNCTIONS
// --------------------------------------------------------------------------
function showToast(message, type = "info") {
    const container = document.getElementById('toast-container');
    const toast = document.createElement('div');
    toast.className = `toast toast-${type}`;
    toast.style.cssText = `
        background-color: var(--bg-surface);
        color: var(--text-primary);
        padding: 0.75rem 1rem;
        border-radius: var(--radius-md);
        border: 1px solid ${type === 'error' ? 'var(--rose-border)' : 'var(--blue-border)'};
        box-shadow: var(--shadow-card);
        margin-bottom: 0.5rem;
        font-size: 0.8125rem;
        display: flex;
        align-items: center;
        gap: 0.5rem;
        animation: fadeIn 0.15s ease-out;
    `;
    const icon = type === 'error' ? 'fa-circle-exclamation text-danger' : 'fa-circle-check text-primary';
    toast.innerHTML = `<i class="fa-solid ${icon}"></i> <span>${escapeHtml(message)}</span>`;

    container.appendChild(toast);
    setTimeout(() => toast.remove(), 4000);
}

function escapeHtml(str) {
    if (!str) return '';
    return String(str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#039;');
}

function debounce(func, wait) {
    let timeout;
    return function executedFunction(...args) {
        const later = () => {
            clearTimeout(timeout);
            func(...args);
        };
        clearTimeout(timeout);
        timeout = setTimeout(later, wait);
    };
}
