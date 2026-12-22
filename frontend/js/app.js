/**
 * Faculty Recruitment Portal
 * Pure HTML/CSS/JS Frontend (uses existing FastAPI backend endpoints unchanged)
 */

const API_BASE = (window.location.protocol === 'file:')
    ? 'http://localhost:8000/api'
    : '/api';

// Application State (in-memory only — no new storage or caching)
let currentSessionId = null;
let currentSessionMeta = null;
let allSessions = [];
let currentCandidates = [];
let currentFlagged = [];
let activeResultFilter = 'all'; // 'all' | 'shortlisted_eligible' | 'ineligible' | 'flagged'
let savedResultsScrollY = 0;
let activeProfileFilename = '';
let statusPollInterval = null;
let uploadMode = 'zip'; // 'zip' | 'files'
let selectedIndividualFiles = [];

// DOM Views
const views = {
    dashboard: document.getElementById('page-dashboard'),
    createSession: document.getElementById('page-create-session'),
    processing: document.getElementById('page-processing'),
    results: document.getElementById('page-results'),
    candidateProfile: document.getElementById('page-candidate-profile'),
};

document.addEventListener('DOMContentLoaded', () => {
    if (window.location.protocol === 'file:') {
        showToast('Accessing via file://. Open via your running server URL for API access.', 'info');
    }
    setupNavigation();
    setupWeightSliders();
    setupUploadDropzone();
    setupFormSubmission();
    setupResultCardFilters();
    setupFilters();
    setupWeightsDrawer();
    setupResumeInfoModal();
    handleInitialRoute();
});

async function handleInitialRoute() {
    const hash = (window.location.hash || '').replace(/^#/, '');
    if (!hash || hash === 'dashboard' || hash === 'sessions') {
        loadDashboardSessions();
        return;
    }
    if (hash === 'new') {
        switchView('createSession');
        return;
    }
    const candMatch = hash.match(/^results\/([^/]+)\/candidate\/([^/]+)$/);
    if (candMatch) {
        await openSessionResults(decodeURIComponent(candMatch[1]));
        openCandidateProfile(decodeURIComponent(candMatch[2]));
        return;
    }
    const resMatch = hash.match(/^results\/([^/]+)(?:\/([^/]+))?$/);
    if (resMatch) {
        if (resMatch[2]) activeResultFilter = decodeURIComponent(resMatch[2]);
        await openSessionResults(decodeURIComponent(resMatch[1]), { preserveFilter: Boolean(resMatch[2]) });
        return;
    }
    const procMatch = hash.match(/^processing\/([^/]+)$/);
    if (procMatch) {
        startProcessingMonitor(decodeURIComponent(procMatch[1]));
        return;
    }
    loadDashboardSessions();
}

// --------------------------------------------------------------------------
// NAVIGATION & VIEW SWITCHING
// --------------------------------------------------------------------------
function switchView(targetView, options = {}) {
    Object.keys(views).forEach(key => {
        if (views[key]) {
            views[key].classList.toggle('active', key === targetView);
        }
    });

    // Highlight top navigation link
    const navMap = {
        dashboard: 'dashboard',
        results: 'dashboard',
        candidateProfile: 'dashboard',
        processing: 'dashboard',
        createSession: null,
    };
    const activeNav = navMap[targetView];
    document.querySelectorAll('.nav-link').forEach(btn => {
        btn.classList.toggle('active', btn.getAttribute('data-view') === activeNav);
    });

    closeNavDropdown();

    if (targetView === 'dashboard') {
        loadDashboardSessions();
    }

    if (options.scrollTo !== undefined) {
        window.scrollTo({ top: options.scrollTo, behavior: 'instant' });
    } else if (!options.preserveScroll) {
        window.scrollTo({ top: 0, behavior: 'instant' });
    }
}

function closeNavDropdown() {
    const menu = document.getElementById('nav-more-menu');
    const trigger = document.getElementById('btn-nav-more');
    if (menu) menu.classList.add('hidden');
    if (trigger) trigger.setAttribute('aria-expanded', 'false');
}

function setupNavigation() {
    const bind = (id, fn) => {
        const el = document.getElementById(id);
        if (el) el.addEventListener('click', fn);
    };

    bind('btn-brand', () => switchView('dashboard'));
    bind('nav-dashboard', () => switchView('dashboard'));

    bind('btn-create-session', () => switchView('createSession'));
    bind('btn-hero-create-session', () => switchView('createSession'));
    bind('btn-cancel-create', () => switchView('dashboard'));
    bind('btn-cancel-create-bottom', () => switchView('dashboard'));

    bind('btn-refresh-data', () => {
        if (views.results && views.results.classList.contains('active') && currentSessionId) {
            openSessionResults(currentSessionId, { preserveFilter: true });
        } else {
            loadDashboardSessions();
        }
    });
    bind('btn-refresh-sessions', () => loadDashboardSessions());

    bind('btn-clear-all-data', () => {
        closeNavDropdown();
        clearAllSessions();
    });

    bind('btn-back-dashboard', () => switchView('dashboard'));
    bind('btn-back-to-results', returnToSessionResults);
    bind('btn-back-to-results-bottom', returnToSessionResults);
    bind('btn-download-report', downloadSessionReport);

    bind('btn-prof-view-resume', () => {
        openResumeInfoModal(activeProfileFilename || 'this resume');
    });

    // Secondary actions dropdown menu (⋮)
    const moreBtn = document.getElementById('btn-nav-more');
    const moreMenu = document.getElementById('nav-more-menu');
    if (moreBtn && moreMenu) {
        moreBtn.addEventListener('click', (e) => {
            e.stopPropagation();
            const isHidden = moreMenu.classList.toggle('hidden');
            moreBtn.setAttribute('aria-expanded', String(!isHidden));
        });
        document.addEventListener('click', (e) => {
            if (!moreMenu.contains(e.target) && e.target !== moreBtn) {
                closeNavDropdown();
            }
        });
        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape') {
                closeNavDropdown();
                closeResumeInfoModal();
            }
        });
    }
}

function returnToSessionResults() {
    switchView('results', { preserveScroll: true });
    requestAnimationFrame(() => {
        window.scrollTo({ top: savedResultsScrollY, behavior: 'instant' });
    });
}

// --------------------------------------------------------------------------
// PRESENTATION FORMATTING HELPERS (display-only; never alter stored values)
// --------------------------------------------------------------------------
function formatCleanNumber(val, maxDecimals = 2) {
    if (val === null || val === undefined || val === '') return null;
    const num = Number(val);
    if (!Number.isFinite(num)) return null;
    const fixed = num.toFixed(maxDecimals);
    return fixed.replace(/\.?0+$/, '');
}

function formatYears(val) {
    const cleaned = formatCleanNumber(val, 2);
    if (cleaned === null) return 'N/A';
    return `${cleaned} ${cleaned === '1' ? 'year' : 'years'}`;
}

function formatScore(val) {
    const cleaned = formatCleanNumber(val, 2);
    return cleaned === null ? 'N/A' : cleaned;
}

function formatCount(val) {
    if (val === null || val === undefined || val === '') return 'N/A';
    const num = Number(val);
    if (!Number.isFinite(num)) return 'N/A';
    return String(Math.round(num));
}

function formatDate(iso) {
    if (!iso) return 'N/A';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return 'N/A';
    return d.toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' });
}

function getInitials(name) {
    if (!name || typeof name !== 'string') return 'NA';
    const cleaned = name.replace(/^(dr\.?|prof\.?|mr\.?|ms\.?|mrs\.?)\s+/i, '').trim();
    const parts = (cleaned || name).split(/\s+/).filter(Boolean);
    if (parts.length === 0) return 'NA';
    if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
    return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
}

function getAvatarTone(index) {
    const tones = ['av-blue', 'av-purple', 'av-teal', 'av-amber', 'av-coral'];
    return tones[Math.abs(index) % tones.length];
}

// Strict backend-only tier badge renderer — NEVER infers or modifies tiers
function renderTierBadge(tier) {
    if (!tier || typeof tier !== 'string' || !tier.trim() || tier.trim().toLowerCase() === 'unknown') {
        return `<span class="tier-badge tier-na">N/A</span>`;
    }
    const t = tier.trim();
    const tl = t.toLowerCase();
    if (tl === 'tier 1') {
        return `<span class="tier-badge tier-1"><i class="fa-solid fa-crown" aria-hidden="true"></i> ${escapeHtml(t)}</span>`;
    }
    if (tl === 'tier 2') {
        return `<span class="tier-badge tier-2">${escapeHtml(t)}</span>`;
    }
    if (tl === 'tier 3') {
        return `<span class="tier-badge tier-3">${escapeHtml(t)}</span>`;
    }
    return `<span class="tier-badge tier-na">${escapeHtml(t)}</span>`;
}

function renderSessionStatusBadge(status) {
    const st = String(status || '').toUpperCase();
    if (st === 'COMPLETED') {
        return `<span class="status-badge status-completed"><i class="fa-solid fa-circle-check" aria-hidden="true"></i> Completed</span>`;
    }
    if (st === 'PROCESSING') {
        return `<span class="status-badge status-processing"><i class="fa-solid fa-spinner fa-spin" aria-hidden="true"></i> Processing</span>`;
    }
    if (st === 'FAILED') {
        return `<span class="status-badge status-failed"><i class="fa-solid fa-circle-xmark" aria-hidden="true"></i> Failed</span>`;
    }
    return `<span class="status-badge status-pending"><i class="fa-regular fa-clock" aria-hidden="true"></i> ${escapeHtml(st ? st.charAt(0) + st.slice(1).toLowerCase() : 'Pending')}</span>`;
}

function renderCandidateStatusBadge(shortlisting) {
    if (shortlisting && shortlisting.shortlisted) {
        return `<span class="status-badge status-shortlisted"><i class="fa-solid fa-star" aria-hidden="true"></i> Shortlisted</span>`;
    }
    if (shortlisting && shortlisting.eligible) {
        return `<span class="status-badge status-eligible"><i class="fa-solid fa-check" aria-hidden="true"></i> Eligible</span>`;
    }
    return `<span class="status-badge status-ineligible"><i class="fa-solid fa-circle-xmark" aria-hidden="true"></i> Ineligible</span>`;
}

function sumDurationYears(items) {
    if (!Array.isArray(items) || items.length === 0) return 0;
    return items.reduce((acc, item) => {
        const d = Number(item && item.duration_years);
        return acc + (Number.isFinite(d) && d > 0 ? d : 0);
    }, 0);
}

function getHighestEducation(educationList) {
    if (!Array.isArray(educationList) || educationList.length === 0) return null;
    const rank = (e) => {
        const q = String(e.qualification_type || '').toLowerCase();
        const d = String(e.degree || '').toLowerCase();
        if (q.includes('post doc') || d.includes('postdoc')) return 90;
        if (q === 'phd' || d.includes('ph.d') || d.includes('doctor')) return 80;
        if (q === 'pg' || d.includes('master') || d.includes('m.tech') || d.includes('m.sc') || d.includes('mca') || d.includes('mba')) return 60;
        if (q === 'ug' || d.includes('bachelor') || d.includes('b.tech') || d.includes('b.sc') || d.includes('bca') || d.includes('b.e')) return 40;
        return 10;
    };
    return [...educationList].sort((a, b) => rank(b) - rank(a))[0];
}

function getDisplayCandidateExp(cand) {
    if (cand.total_experience !== undefined && cand.total_experience !== null) {
        const v = Number(cand.total_experience);
        if (Number.isFinite(v)) return v;
    }
    const acad = (cand.experience && cand.experience.academic) || [];
    const prof = (cand.experience && (cand.experience.professional || cand.experience.industry)) || [];
    return sumDurationYears(acad) + sumDurationYears(prof);
}

function isFlaggedManualReview(entry) {
    const err = String((entry && entry.error) || '').toLowerCase();
    return err.includes('manual screening required') || err.includes('25,000');
}

function cleanFlaggedReason(entry) {
    const raw = String((entry && entry.error) || '').trim();
    if (!raw) return 'Flagged for manual review.';
    // Ensure no internal filesystem paths appear
    return raw.replace(/\/[\w./-]+/g, '[file]').replace(/[A-Za-z]:\\[\w.\\-]+/g, '[file]');
}

// --------------------------------------------------------------------------
// 1. DASHBOARD & SELECTION SESSIONS LIST
// --------------------------------------------------------------------------
async function loadDashboardSessions() {
    const tbodyDash = document.getElementById('tbody-sessions');

    try {
        const res = await fetch(`${API_BASE}/sessions`);
        if (!res.ok) throw new Error(`Server returned HTTP ${res.status}`);
        const sessions = await res.json();
        allSessions = Array.isArray(sessions) ? sessions : [];

        renderDashboardKPIs(allSessions);
        renderSessionsTable(tbodyDash, allSessions, false);

        const pill = document.getElementById('sessions-page-count');
        if (pill) pill.textContent = formatCount(allSessions.length);
    } catch (err) {
        console.error('Error loading selection sessions:', err);
        const errHtml = `
            <tr>
                <td colspan="8" class="table-state">
                    <i class="fa-solid fa-triangle-exclamation fa-2x" style="color: var(--dau-coral);" aria-hidden="true"></i>
                    <p style="font-weight: 700; color: var(--dau-coral);">Unable to load selection sessions</p>
                    <p style="font-size: 0.82rem;">${escapeHtml(err.message)}</p>
                    <button type="button" class="btn btn-outline btn-sm" style="margin-top: 10px;" onclick="loadDashboardSessions()">
                        <i class="fa-solid fa-rotate" aria-hidden="true"></i> Retry
                    </button>
                </td>
            </tr>`;
        if (tbodyDash) tbodyDash.innerHTML = errHtml;
        showToast('Error loading faculty recruitment sessions: ' + err.message, 'error');
    }
}

function renderDashboardKPIs(sessions) {
    let totalResumes = 0;
    let totalShortlisted = 0;
    let totalFlagged = 0;

    sessions.forEach(s => {
        totalResumes += Number(s.processed_candidates || 0);
        totalShortlisted += Number(s.shortlisted_candidates || 0);
        totalFlagged += Number(s.failed_candidates || 0);
    });

    const setText = (id, val) => {
        const el = document.getElementById(id);
        if (el) el.textContent = val;
    };
    setText('stat-sessions-count', formatCount(sessions.length));
    setText('stat-resumes-count', formatCount(totalResumes));
    setText('stat-shortlisted-count', formatCount(totalShortlisted));
    setText('stat-flagged-count', formatCount(totalFlagged));
}

function renderSessionsTable(tbody, sessions, isRecent) {
    if (!tbody) return;
    tbody.innerHTML = '';

    if (!sessions || sessions.length === 0) {
        tbody.innerHTML = `
            <tr>
                <td colspan="8" class="table-state">
                    <i class="fa-solid fa-folder-open fa-2x" style="color: var(--text-muted);" aria-hidden="true"></i>
                    <p style="font-weight: 700;">No selection sessions found.</p>
                    <p style="font-size: 0.82rem;">Click "New Session" to create your first recruitment session.</p>
                </td>
            </tr>`;
        return;
    }

    sessions.forEach(s => {
        const minExp = formatYears(s.minimum_experience);
        const tr = document.createElement('tr');
        tr.innerHTML = `
            <td data-label="Position">
                <div class="cell-pos-title">${escapeHtml(s.job_title || 'Untitled Position')}</div>
                <div class="cell-pos-id">${escapeHtml(s.session_id || 'N/A')}</div>
            </td>
            <td data-label="Requirements">
                <div class="cell-req-line"><strong>${escapeHtml(s.required_degree || 'N/A')}</strong></div>
                <div class="cell-req-line">Min ${escapeHtml(minExp)} exp</div>
            </td>
            <td data-label="Resumes" class="col-num">${formatCount(s.total_candidates || 0)}</td>
            <td data-label="Target" class="col-num">${formatCount(s.top_n || 0)}</td>
            <td data-label="Shortlisted" class="col-num" style="color: var(--dau-teal);">${formatCount(s.shortlisted_candidates || 0)}</td>
            <td data-label="Status">${renderSessionStatusBadge(s.processing_status)}</td>
            <td data-label="Created Date">${escapeHtml(formatDate(s.created_at))}</td>
            <td data-label="">
                <div class="row-actions">
                    <button type="button" class="btn-view" onclick="openSessionResults('${escapeHtml(s.session_id)}')">
                        <i class="fa-solid fa-eye" aria-hidden="true"></i> View Results
                    </button>
                    <button type="button" class="btn btn-danger-outline btn-sm" onclick="deleteSingleSession('${escapeHtml(s.session_id)}')" title="Delete Session" aria-label="Delete session ${escapeHtml(s.session_id)}">
                        <i class="fa-solid fa-trash" aria-hidden="true"></i>
                    </button>
                </div>
            </td>
        `;
        tbody.appendChild(tr);
    });
}

async function deleteSingleSession(sessionId) {
    if (!confirm(`Are you sure you want to delete session ${sessionId}? This will remove all candidate files and evaluation results.`)) {
        return;
    }
    try {
        const res = await fetch(`${API_BASE}/sessions/${sessionId}`, { method: 'DELETE' });
        if (!res.ok) throw new Error('Failed to delete session');
        showToast(`Session ${sessionId} deleted successfully`, 'success');
        loadDashboardSessions();
    } catch (err) {
        showToast('Error deleting session: ' + err.message, 'error');
    }
}

async function clearAllSessions() {
    if (!confirm('Are you sure you want to clear ALL selection sessions and candidate data? This action cannot be undone.')) {
        return;
    }
    try {
        const res = await fetch(`${API_BASE}/sessions/clear`, { method: 'DELETE' });
        if (!res.ok) throw new Error('Failed to clear data');
        showToast('All selection sessions cleared successfully', 'success');
        loadDashboardSessions();
    } catch (err) {
        showToast('Error clearing data: ' + err.message, 'error');
    }
}

// Expose handlers used by inline onclick attributes
window.deleteSingleSession = deleteSingleSession;
window.clearAllSessions = clearAllSessions;
window.openSessionResults = openSessionResults;
window.openCandidateProfile = openCandidateProfile;
window.openCandidateModal = openCandidateProfile;
window.openResumeInfoModal = openResumeInfoModal;
window.loadDashboardSessions = loadDashboardSessions;
window.switchView = switchView;

// --------------------------------------------------------------------------
// 2. CREATE SESSION & WEIGHTS LOGIC (unchanged validation & API calls)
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

        const total = parseInt(sEdu.value, 10) + parseInt(sPub.value, 10) + parseInt(sAcad.value, 10) + parseInt(sInd.value, 10);
        const badge = document.getElementById('weight-total-indicator');
        badge.textContent = `Total: ${total}%`;
        badge.className = total === 100 ? 'status-badge status-completed' : 'status-badge status-failed';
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
                <span><i class="fa-solid fa-file-lines icon-blue" aria-hidden="true"></i> <strong>${escapeHtml(f.name)}</strong> <span style="color: var(--text-muted);">(${(f.size / 1024).toFixed(1)} KB)</span></span>
                <button type="button" class="selected-file-remove" data-remove-idx="${idx}" title="Remove file" aria-label="Remove ${escapeHtml(f.name)}">
                    <i class="fa-solid fa-xmark" aria-hidden="true"></i>
                </button>
            </div>
        `).join('');

        filesListDiv.querySelectorAll('.selected-file-remove').forEach(btn => {
            btn.addEventListener('click', () => {
                const idx = parseInt(btn.getAttribute('data-remove-idx'), 10);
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
        } else if (selectedIndividualFiles.length > 0) {
            const totalKB = selectedIndividualFiles.reduce((acc, f) => acc + f.size, 0) / 1024;
            fileNameDiv.textContent = `Selected ${selectedIndividualFiles.length} resume file(s) (${(totalKB / 1024).toFixed(2)} MB total)`;
            fileNameDiv.classList.remove('hidden');
        } else {
            fileNameDiv.classList.add('hidden');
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
            showToast(`${skippedInvalid} file(s) skipped (only non-empty .pdf, .docx, .txt supported)`, 'error');
        }
        if (skippedDuplicates > 0) {
            showToast(`${skippedDuplicates} duplicate file(s) skipped`, 'info');
        }
        renderIndividualFiles();
        updateSelectionSummary();
    };

    const setUploadMode = (mode) => {
        uploadMode = mode;
        modeTabs.forEach(tab => {
            const active = tab.getAttribute('data-upload-mode') === mode;
            tab.classList.toggle('active', active);
            tab.setAttribute('aria-selected', String(active));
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

    const openPicker = () => (uploadMode === 'zip' ? zipInput.click() : filesInput.click());

    browseBtn.addEventListener('click', openPicker);
    dropzone.addEventListener('click', (e) => {
        if (e.target !== browseBtn && !browseBtn.contains(e.target)) openPicker();
    });

    zipInput.addEventListener('change', () => {
        if (zipInput.files.length > 0 && !zipInput.files[0].name.toLowerCase().endsWith('.zip')) {
            showToast('Please select a valid .zip archive', 'error');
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
                showToast('ZIP mode requires a .zip file (switch to Individual Resumes for PDF/DOCX/TXT)', 'error');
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
        xhr.onerror = () => reject(new Error('Network error during file upload'));
        xhr.send(formData);
    });
}

function setupFormSubmission() {
    const form = document.getElementById('form-create-session');
    if (!form) return;

    form.addEventListener('submit', async (e) => {
        e.preventDefault();

        const sEdu = parseInt(document.getElementById('weight_education').value, 10);
        const sPub = parseInt(document.getElementById('weight_publication').value, 10);
        const sAcad = parseInt(document.getElementById('weight_academic').value, 10);
        const sInd = parseInt(document.getElementById('weight_industry').value, 10);

        if (sEdu + sPub + sAcad + sInd !== 100) {
            showToast('Scoring weights must sum to exactly 100%', 'error');
            return;
        }

        const zipInput = document.getElementById('zip_file_input');
        if (uploadMode === 'zip' && (!zipInput.files || zipInput.files.length === 0)) {
            showToast('Please select a ZIP file containing candidate resumes', 'error');
            return;
        }
        if (uploadMode === 'files' && selectedIndividualFiles.length === 0) {
            showToast('Please select at least one resume file (.pdf, .docx, or .txt)', 'error');
            return;
        }

        const btnSubmit = document.getElementById('btn-submit-session');
        const progressWrap = document.getElementById('upload-progress-wrap');
        const progressFill = document.getElementById('upload-progress-fill');
        const progressPct = document.getElementById('upload-progress-pct');
        const progressLabel = document.getElementById('upload-progress-label');

        btnSubmit.disabled = true;
        btnSubmit.innerHTML = `<i class="fa-solid fa-spinner fa-spin" aria-hidden="true"></i> Creating Session & Uploading...`;

        try {
            const sessionPayload = {
                job_title: document.getElementById('job_title').value,
                job_description: document.getElementById('job_description').value,
                required_degree: document.getElementById('required_degree').value,
                required_specialization: document.getElementById('required_specialization').value,
                minimum_experience: parseFloat(document.getElementById('minimum_experience').value),
                minimum_publications: parseInt(document.getElementById('minimum_publications').value, 10),
                publication_window_years: parseInt(document.getElementById('publication_window_years').value, 10),
                top_n: parseInt(document.getElementById('top_n').value, 10),
                scoring_weights: {
                    education: sEdu / 100.0,
                    publication: sPub / 100.0,
                    academic_experience: sAcad / 100.0,
                    industry_experience: sInd / 100.0,
                },
            };

            const createRes = await fetch(`${API_BASE}/sessions`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(sessionPayload),
            });
            if (!createRes.ok) {
                const errData = await createRes.json().catch(() => ({}));
                throw new Error(errData.detail || `Session creation failed (${createRes.status})`);
            }
            const sessionData = await createRes.json();
            currentSessionId = sessionData.session_id;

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

            const startRes = await fetch(`${API_BASE}/sessions/${currentSessionId}/start`, {
                method: 'POST',
            });
            if (!startRes.ok) {
                const errData = await startRes.json().catch(() => ({}));
                throw new Error(errData.detail || 'Failed to start processing job');
            }

            showToast(`Session ${currentSessionId} created! Processing started.`, 'success');
            btnSubmit.disabled = false;
            btnSubmit.innerHTML = `<i class="fa-solid fa-play" aria-hidden="true"></i> Create Selection Session & Start Processing`;
            if (progressWrap) progressWrap.classList.add('hidden');
            selectedIndividualFiles = [];
            zipInput.value = '';

            startProcessingMonitor(currentSessionId);
        } catch (err) {
            showToast('Error creating session: ' + (err.message || ''), 'error');
            if (progressWrap) progressWrap.classList.add('hidden');
            btnSubmit.disabled = false;
            btnSubmit.innerHTML = `<i class="fa-solid fa-play" aria-hidden="true"></i> Create Selection Session & Start Processing`;
        }
    });
}

// --------------------------------------------------------------------------
// 3. PROCESSING MONITOR (exact existing 2s polling)
// --------------------------------------------------------------------------
function startProcessingMonitor(sessionId) {
    currentSessionId = sessionId;
    switchView('processing');
    document.getElementById('proc-session-title').textContent = `Session ID: ${sessionId}`;
    document.getElementById('proc-action-bar').classList.add('hidden');

    if (statusPollInterval) clearInterval(statusPollInterval);
    pollProcessingStatus();
    statusPollInterval = setInterval(pollProcessingStatus, 2000);

    document.getElementById('btn-view-results').onclick = () => openSessionResults(sessionId);
}

async function pollProcessingStatus() {
    if (!currentSessionId) return;
    try {
        const res = await fetch(`${API_BASE}/sessions/${currentSessionId}/status`);
        if (!res.ok) return;
        const data = await res.json();

        const pct = Number(data.percentage || 0);
        document.getElementById('proc-percentage-text').textContent = `${Math.round(pct)}%`;
        document.getElementById('proc-bar-fill').style.width = `${pct}%`;

        document.getElementById('proc-stage-badge').textContent = data.stage || data.status;
        document.getElementById('proc-stat-total').textContent = formatCount(data.total || 0);
        document.getElementById('proc-stat-processed').textContent = formatCount(data.processed || 0);
        document.getElementById('proc-stat-failed').textContent = formatCount(data.failed || 0);

        document.getElementById('proc-detail-msg').textContent = `Stage: ${data.stage}. Processed ${data.processed} of ${data.total} candidate resumes...`;

        if (data.status === 'COMPLETED') {
            clearInterval(statusPollInterval);
            document.getElementById('proc-detail-msg').textContent = `Processing complete! Shortlisted ${data.shortlisted} candidates out of ${data.total}.`;
            document.getElementById('proc-action-bar').classList.remove('hidden');
            showToast('Resume processing completed successfully!', 'success');
        } else if (data.status === 'FAILED') {
            clearInterval(statusPollInterval);
            document.getElementById('proc-detail-msg').textContent = `Processing failed. ${data.error_message || ''}`;
            showToast('Processing job failed', 'error');
        }
    } catch (err) {
        console.error('Status polling error:', err);
    }
}

// --------------------------------------------------------------------------
// 4. SESSION RESULTS PAGE (BANNER, REQUIREMENTS, 4 CARDS, TABLE)
// --------------------------------------------------------------------------
function setupWeightsDrawer() {
    const btn = document.getElementById('btn-toggle-weights');
    const drawer = document.getElementById('req-weights-drawer');
    const icon = document.getElementById('weights-toggle-icon');
    if (!btn || !drawer) return;

    btn.addEventListener('click', () => {
        const nowHidden = drawer.classList.toggle('hidden');
        btn.setAttribute('aria-expanded', String(!nowHidden));
        if (icon) {
            icon.className = nowHidden ? 'fa-solid fa-caret-right' : 'fa-solid fa-caret-down';
        }
    });
}

function setupResultCardFilters() {
    document.querySelectorAll('.result-card').forEach(card => {
        card.addEventListener('click', () => {
            const filter = card.getAttribute('data-filter') || 'all';
            setActiveResultFilter(filter);
        });
    });
}

function setActiveResultFilter(filter) {
    activeResultFilter = filter;
    document.querySelectorAll('.result-card').forEach(c => {
        const isActive = c.getAttribute('data-filter') === filter;
        c.classList.toggle('active', isActive);
        c.setAttribute('aria-selected', String(isActive));
    });

    const titleMap = {
        all: 'Candidate results',
        shortlisted_eligible: 'Shortlisted & eligible candidates',
        ineligible: 'Ineligible candidates',
        flagged: 'Flagged resumes (Manual review)',
    };
    const titleEl = document.getElementById('results-panel-title');
    if (titleEl) titleEl.textContent = titleMap[filter] || 'Candidate results';

    renderFilteredResults();
}

function setupFilters() {
    const searchEl = document.getElementById('search-candidate');
    const sortEl = document.getElementById('sort-by');
    if (searchEl) {
        searchEl.addEventListener('input', debounce(() => renderFilteredResults(), 180));
    }
    if (sortEl) {
        sortEl.addEventListener('change', () => renderFilteredResults());
    }
}

async function openSessionResults(sessionId, options = {}) {
    currentSessionId = sessionId;
    if (statusPollInterval) clearInterval(statusPollInterval);

    if (!options.preserveFilter) {
        activeResultFilter = 'all';
        const searchEl = document.getElementById('search-candidate');
        const sortEl = document.getElementById('sort-by');
        if (searchEl) searchEl.value = '';
        if (sortEl) sortEl.value = 'rank';
    }

    // Reset weights drawer collapsed state
    const drawer = document.getElementById('req-weights-drawer');
    const toggleBtn = document.getElementById('btn-toggle-weights');
    const toggleIcon = document.getElementById('weights-toggle-icon');
    if (drawer && !options.preserveFilter) drawer.classList.add('hidden');
    if (toggleBtn && !options.preserveFilter) toggleBtn.setAttribute('aria-expanded', 'false');
    if (toggleIcon && !options.preserveFilter) toggleIcon.className = 'fa-solid fa-caret-right';

    switchView('results');

    const tbody = document.getElementById('tbody-candidates');
    if (tbody) {
        tbody.innerHTML = `
            <tr>
                <td colspan="8" class="table-state">
                    <i class="fa-solid fa-spinner fa-spin fa-lg" aria-hidden="true"></i>
                    <p>Loading candidate evaluations...</p>
                </td>
            </tr>`;
    }

    try {
        // Use existing backend endpoints only (no new API calls)
        const [sessionRes, candRes, failedRes] = await Promise.all([
            fetch(`${API_BASE}/sessions/${sessionId}`),
            fetch(`${API_BASE}/sessions/${sessionId}/candidates?sort_by=rank`),
            fetch(`${API_BASE}/sessions/${sessionId}/failed_candidates`),
        ]);

        if (!sessionRes.ok) throw new Error('Failed to fetch session details');
        if (!candRes.ok) throw new Error('Failed to load candidates');

        currentSessionMeta = await sessionRes.json();
        const candPayload = await candRes.json();
        currentCandidates = Array.isArray(candPayload.candidates) ? candPayload.candidates : [];

        if (failedRes.ok) {
            const failedPayload = await failedRes.json();
            currentFlagged = Array.isArray(failedPayload.failed_candidates) ? failedPayload.failed_candidates : [];
        } else {
            currentFlagged = [];
        }

        renderSessionBanner(currentSessionMeta, currentCandidates, currentFlagged);
        renderSessionRequirements(currentSessionMeta);
        updateResultCardCounts();
        setActiveResultFilter(activeResultFilter);
    } catch (err) {
        showToast('Error opening session results: ' + err.message, 'error');
        if (tbody) {
            tbody.innerHTML = `
                <tr>
                    <td colspan="8" class="table-state">
                        <i class="fa-solid fa-triangle-exclamation fa-2x" style="color: var(--dau-coral);" aria-hidden="true"></i>
                        <p style="font-weight: 700; color: var(--dau-coral);">Unable to load session results</p>
                        <p style="font-size: 0.82rem;">${escapeHtml(err.message)}</p>
                    </td>
                </tr>`;
        }
    }
}

function getUniqueFlaggedList() {
    const seen = new Set();
    return currentFlagged.filter(f => {
        const key = f.candidate_id || f.filename;
        if (!key || seen.has(key)) return false;
        seen.add(key);
        return true;
    });
}

function renderSessionBanner(s, candidates, flagged) {
    document.getElementById('res-session-id').textContent = s.session_id || 'N/A';
    document.getElementById('res-job-title').textContent = s.job_title || 'Selection Session';
    document.getElementById('res-session-date').textContent = formatDate(s.created_at);

    const uniqueTotal = getUniqueTotalCount(candidates, flagged);
    document.getElementById('res-session-total').textContent = `${uniqueTotal} ${uniqueTotal === 1 ? 'resume' : 'resumes'}`;

    const pill = document.getElementById('res-session-status-pill');
    const st = String(s.processing_status || '').toUpperCase();
    pill.className = 'banner-status-pill';
    if (st === 'COMPLETED') {
        pill.textContent = '● Completed';
    } else if (st === 'PROCESSING') {
        pill.textContent = '● Processing';
        pill.classList.add('is-processing');
    } else if (st === 'FAILED') {
        pill.textContent = '● Failed';
        pill.classList.add('is-failed');
    } else {
        pill.textContent = `● ${st ? st.charAt(0) + st.slice(1).toLowerCase() : 'Pending'}`;
        pill.classList.add('is-pending');
    }
}

function renderSessionRequirements(s) {
    document.getElementById('req-degree').textContent = s.required_degree || 'N/A';
    document.getElementById('req-min-exp').textContent = formatYears(s.minimum_experience);
    const minPubs = Number(s.minimum_publications ?? 0);
    document.getElementById('req-min-pubs').textContent = `${formatCount(minPubs)} ${minPubs === 1 ? 'paper' : 'papers'}`;
    const winYrs = Number(s.publication_window_years ?? 0);
    document.getElementById('req-pub-window').textContent = `Last ${formatCount(winYrs)} ${winYrs === 1 ? 'year' : 'years'}`;
    const topN = Number(s.top_n ?? 0);
    document.getElementById('req-top-n').textContent = `${formatCount(topN)} ${topN === 1 ? 'candidate' : 'candidates'}`;

    // All accepted specializations — never truncated, wrapped naturally
    const specWrap = document.getElementById('req-spec-badges');
    specWrap.innerHTML = '';
    const specList = String(s.required_specialization || '')
        .split(/[,;|]+/)
        .map(v => v.trim())
        .filter(Boolean);

    if (specList.length === 0) {
        specWrap.innerHTML = `<span class="spec-badge">Any</span>`;
    } else {
        specList.forEach(spec => {
            const chip = document.createElement('span');
            chip.className = 'spec-badge';
            chip.textContent = spec;
            specWrap.appendChild(chip);
        });
    }

    // Actual configured scoring weights from session
    const w = s.scoring_weights || {};
    const weightsGrid = document.getElementById('req-weights-grid');
    const items = [
        { label: 'Education', pct: (Number(w.education || 0) * 100), cls: 'fill-blue' },
        { label: 'Publications', pct: (Number(w.publication || 0) * 100), cls: 'fill-teal' },
        { label: 'Academic experience', pct: (Number(w.academic_experience || 0) * 100), cls: 'fill-purple' },
        { label: 'Professional experience', pct: (Number(w.industry_experience || 0) * 100), cls: 'fill-gold' },
    ];
    weightsGrid.innerHTML = items.map(it => {
        const pctStr = formatCleanNumber(it.pct, 1) ?? '0';
        const barW = Math.max(0, Math.min(100, it.pct));
        return `
            <div class="wdisp-item">
                <div class="wdisp-top"><span>${it.label}</span><strong>${pctStr}%</strong></div>
                <div class="progress-track"><div class="progress-fill ${it.cls}" style="width: ${barW}%;"></div></div>
            </div>`;
    }).join('');
}

function getUniqueTotalCount(candidates, flagged) {
    const ids = new Set();
    (candidates || []).forEach(c => { if (c.candidate_id) ids.add(c.candidate_id); });
    (flagged || []).forEach(f => {
        const key = f.candidate_id || f.filename;
        if (key) ids.add(key);
    });
    return ids.size;
}

function updateResultCardCounts() {
    const uniqueFlagged = getUniqueFlaggedList();
    const shortlistedEligible = currentCandidates.filter(c => c.shortlisting && (c.shortlisting.shortlisted || c.shortlisting.eligible)).length;
    const ineligible = currentCandidates.filter(c => !c.shortlisting || (!c.shortlisting.shortlisted && !c.shortlisting.eligible)).length;
    const allTotal = getUniqueTotalCount(currentCandidates, uniqueFlagged);

    document.getElementById('rcount-all').textContent = formatCount(allTotal);
    document.getElementById('rcount-shortlisted-eligible').textContent = formatCount(shortlistedEligible);
    document.getElementById('rcount-ineligible').textContent = formatCount(ineligible);
    document.getElementById('rcount-flagged').textContent = formatCount(uniqueFlagged.length);
}

function renderFilteredResults() {
    const tableWrap = document.getElementById('candidates-table-wrap');
    const flaggedSection = document.getElementById('flagged-resumes-section');
    const controlsWrap = document.getElementById('results-controls-wrap');

    const query = (document.getElementById('search-candidate')?.value || '').trim().toLowerCase();
    const sortBy = document.getElementById('sort-by')?.value || 'rank';

    // Flagged-only view
    if (activeResultFilter === 'flagged') {
        tableWrap.classList.add('hidden');
        if (controlsWrap) controlsWrap.classList.add('hidden');
        flaggedSection.classList.remove('hidden');
        renderFlaggedResumesList(getUniqueFlaggedList(), true);
        return;
    }

    if (controlsWrap) controlsWrap.classList.remove('hidden');
    tableWrap.classList.remove('hidden');

    // Filter evaluated candidates
    let list = [...currentCandidates];
    if (activeResultFilter === 'shortlisted_eligible') {
        list = list.filter(c => c.shortlisting && (c.shortlisting.shortlisted || c.shortlisting.eligible));
    } else if (activeResultFilter === 'ineligible') {
        list = list.filter(c => !c.shortlisting || (!c.shortlisting.shortlisted && !c.shortlisting.eligible));
    }

    // Client-side search across name, email, designation
    if (query) {
        list = list.filter(c => {
            const p = c.personal_information || {};
            return (p.full_name || '').toLowerCase().includes(query)
                || (p.email || '').toLowerCase().includes(query)
                || (p.current_designation || '').toLowerCase().includes(query);
        });
    }

    // Sorting (default rank: shortlisted first in rank order, eligible next in rank order, ineligible last)
    if (sortBy === 'rank') {
        list.sort((a, b) => {
            const sa = a.shortlisting || {};
            const sb = b.shortlisting || {};
            const tierA = sa.shortlisted ? 0 : (sa.eligible ? 1 : 2);
            const tierB = sb.shortlisted ? 0 : (sb.eligible ? 1 : 2);
            if (tierA !== tierB) return tierA - tierB;
            const ra = sa.rank !== null && sa.rank !== undefined ? sa.rank : 9999;
            const rb = sb.rank !== null && sb.rank !== undefined ? sb.rank : 9999;
            if (ra !== rb) return ra - rb;
            return Number(sb.final_score || 0) - Number(sa.final_score || 0);
        });
    } else if (sortBy === 'final_score') {
        list.sort((a, b) => Number((b.shortlisting || {}).final_score || 0) - Number((a.shortlisting || {}).final_score || 0));
    } else if (sortBy === 'name') {
        list.sort((a, b) => String((a.personal_information || {}).full_name || '').localeCompare(String((b.personal_information || {}).full_name || '')));
    }

    renderCandidatesTable(list);

    // In "All candidates", display simplified flagged resumes underneath
    if (activeResultFilter === 'all') {
        let flaggedList = getUniqueFlaggedList();
        if (query) {
            flaggedList = flaggedList.filter(f =>
                String(f.full_name || f.filename || '').toLowerCase().includes(query)
                || String(f.error || '').toLowerCase().includes(query)
            );
        }
        if (flaggedList.length > 0) {
            flaggedSection.classList.remove('hidden');
            renderFlaggedResumesList(flaggedList, false);
        } else {
            flaggedSection.classList.add('hidden');
            flaggedSection.innerHTML = '';
        }
    } else {
        flaggedSection.classList.add('hidden');
        flaggedSection.innerHTML = '';
    }
}

function renderCandidatesTable(candidates) {
    const tbody = document.getElementById('tbody-candidates');
    if (!tbody) return;
    tbody.innerHTML = '';

    if (!candidates || candidates.length === 0) {
        tbody.innerHTML = `
            <tr>
                <td colspan="8" class="table-state">
                    <i class="fa-solid fa-user-slash fa-2x" style="color: var(--text-muted);" aria-hidden="true"></i>
                    <p>No candidates match the current filter.</p>
                </td>
            </tr>`;
        return;
    }

    candidates.forEach((cand, idx) => {
        const s = cand.shortlisting || {};
        const p = cand.personal_information || {};
        const fullName = p.full_name || 'Unnamed Candidate';
        const desig = p.current_designation || 'N/A';

        const highestEdu = getHighestEducation(cand.education);
        const degText = highestEdu ? (highestEdu.degree || highestEdu.qualification_type || 'N/A') : 'N/A';
        const specText = highestEdu ? (highestEdu.stream || '') : '';
        const tierBadge = highestEdu ? renderTierBadge(highestEdu.institution_tier) : '';

        const expVal = getDisplayCandidateExp(cand);
        const expText = `${formatCleanNumber(expVal, 1) ?? '0'}y`;
        const pubCount = Array.isArray(cand.publications) ? cand.publications.length : 0;

        const scoreVal = Number(s.final_score || 0);
        const scoreWidth = Math.max(0, Math.min(100, scoreVal));
        const scoreBarClass = s.shortlisted ? 'fill-teal' : (s.eligible ? 'fill-purple' : 'fill-coral');
        const scoreColor = s.shortlisted ? 'var(--dau-teal)' : (s.eligible ? 'var(--dau-purple)' : 'var(--dau-coral)');

        const rankHtml = s.rank !== null && s.rank !== undefined
            ? `<span class="rank-pill">#${s.rank}</span>`
            : `<span class="rank-none">—</span>`;

        const tr = document.createElement('tr');
        if (s.shortlisted) tr.className = 'row-highlight';
        tr.innerHTML = `
            <td data-label="Rank">${rankHtml}</td>
            <td data-label="">
                <div class="cand-cell">
                    <span class="cand-avatar ${getAvatarTone(idx)}" aria-hidden="true">${escapeHtml(getInitials(fullName))}</span>
                    <div class="cand-meta">
                        <div class="cand-name">${escapeHtml(fullName)}</div>
                        <div class="cand-desig">${escapeHtml(desig)}</div>
                    </div>
                </div>
            </td>
            <td data-label="Qualification">
                <div class="qual-main">${escapeHtml(degText)}${specText ? ` · ${escapeHtml(specText)}` : ''}</div>
                ${tierBadge ? `<div class="qual-sub">${tierBadge}</div>` : ''}
            </td>
            <td data-label="Exp."><strong>${escapeHtml(expText)}</strong></td>
            <td data-label="Pubs" class="col-pubs">${formatCount(pubCount)}</td>
            <td data-label="Score">
                <div class="score-cell">
                    <span class="score-num" style="color: ${scoreColor};">${formatScore(scoreVal)} <span class="score-denom">/ 100</span></span>
                    <div class="progress-track"><div class="progress-fill ${scoreBarClass}" style="width: ${scoreWidth}%;"></div></div>
                </div>
            </td>
            <td data-label="Status">${renderCandidateStatusBadge(s)}</td>
            <td data-label="" class="col-profile">
                <button type="button" class="btn-view" onclick="openCandidateProfile('${escapeHtml(cand.candidate_id)}')">
                    View <i class="fa-solid fa-chevron-right" aria-hidden="true"></i>
                </button>
            </td>
        `;
        tbody.appendChild(tr);
    });
}

// Simplified Flagged Resumes — ONLY name (fallback: filename), reason, View Resume button
// NEVER renders raw extracted resume text or internal filesystem paths!
function renderFlaggedResumesList(flaggedList, showEmpty) {
    const container = document.getElementById('flagged-resumes-section');
    if (!container) return;
    container.innerHTML = '';

    if (!flaggedList || flaggedList.length === 0) {
        if (showEmpty) {
            container.innerHTML = `
                <div class="flagged-empty">
                    <i class="fa-solid fa-circle-check fa-2x" style="color: var(--dau-teal); margin-bottom: 8px;" aria-hidden="true"></i>
                    <p style="font-weight: 700; color: var(--dau-navy);">No flagged resumes</p>
                    <p>All resumes in this session were evaluated automatically.</p>
                </div>`;
        }
        return;
    }

    flaggedList.forEach(f => {
        const displayName = (f.full_name && String(f.full_name).trim()) || f.filename || f.candidate_id || 'Unnamed Resume';
        const reason = cleanFlaggedReason(f);
        const labelPrefix = isFlaggedManualReview(f) ? 'Flagged for manual review' : 'Processing issue';

        const row = document.createElement('div');
        row.className = 'flagged-row';
        row.innerHTML = `
            <div class="flagged-row-info">
                <i class="fa-solid fa-triangle-exclamation flagged-row-icon" aria-hidden="true"></i>
                <div>
                    <div class="flagged-row-name">${escapeHtml(displayName)}</div>
                    <div class="flagged-row-reason">${escapeHtml(labelPrefix)} · ${escapeHtml(reason)}</div>
                </div>
            </div>
            <button type="button" class="btn-view-resume" onclick="openResumeInfoModal('${escapeHtml(f.filename || displayName)}')">
                <i class="fa-regular fa-file-pdf" aria-hidden="true"></i> View Resume
            </button>
        `;
        container.appendChild(row);
    });
}

// --------------------------------------------------------------------------
// 5. SINGLE-PAGE CANDIDATE PROFILE (NO TABS, NO NESTED SCROLL)
// --------------------------------------------------------------------------
function openCandidateProfile(candidateId) {
    const cand = currentCandidates.find(c => c.candidate_id === candidateId);
    if (!cand) return;

    savedResultsScrollY = window.scrollY;
    activeProfileFilename = cand.source_file || 'this resume';

    const p = cand.personal_information || {};
    const s = cand.shortlisting || {};
    const fullName = p.full_name || 'Unnamed Candidate';
    const highestEdu = getHighestEducation(cand.education);
    const acads = (cand.experience && cand.experience.academic) || [];
    const profs = (cand.experience && (cand.experience.professional || cand.experience.industry)) || [];
    const pubs = Array.isArray(cand.publications) ? cand.publications : [];

    const totalAcadYrs = sumDurationYears(acads);
    const totalProfYrs = sumDurationYears(profs);

    // 10.1 Profile Header
    document.getElementById('prof-avatar').textContent = getInitials(fullName);
    document.getElementById('prof-name').textContent = fullName;
    document.getElementById('prof-desig').textContent = p.current_designation || 'N/A';

    const statusBadge = document.getElementById('prof-status-badge');
    if (s.shortlisted) {
        statusBadge.className = 'status-badge status-shortlisted';
        statusBadge.innerHTML = `<i class="fa-solid fa-star" aria-hidden="true"></i> Shortlisted`;
    } else if (s.eligible) {
        statusBadge.className = 'status-badge status-eligible';
        statusBadge.innerHTML = `<i class="fa-solid fa-check" aria-hidden="true"></i> Eligible`;
    } else {
        statusBadge.className = 'status-badge status-ineligible';
        statusBadge.innerHTML = `<i class="fa-solid fa-circle-xmark" aria-hidden="true"></i> Ineligible`;
    }

    document.getElementById('prof-rank-chip').textContent = s.rank ? `Rank #${s.rank}` : 'Unranked';
    document.getElementById('prof-id-chip').textContent = cand.candidate_id || 'N/A';
    document.getElementById('prof-email').textContent = p.email || 'N/A';
    document.getElementById('prof-phone').textContent = p.phone || 'N/A';
    document.getElementById('prof-file').textContent = cand.source_file || 'N/A';
    document.getElementById('prof-hero-score').textContent = formatScore(s.final_score);

    const qualLine = document.getElementById('prof-qual-line');
    if (highestEdu) {
        qualLine.innerHTML = `
            <span>${escapeHtml(highestEdu.degree || highestEdu.qualification_type || 'N/A')}${highestEdu.stream ? ` · ${escapeHtml(highestEdu.stream)}` : ''}</span>
            ${highestEdu.university ? `<span style="opacity:0.65;">·</span><span>${escapeHtml(highestEdu.university)}</span>` : ''}
            ${renderTierBadge(highestEdu.institution_tier)}
        `;
    } else {
        qualLine.textContent = 'Qualification details unavailable';
    }

    // 10.2 Summary Cards
    document.getElementById('prof-sum-score').textContent = formatScore(s.final_score);
    document.getElementById('prof-sum-rank').textContent = s.rank ? `#${s.rank}` : 'N/A';
    document.getElementById('prof-sum-tier').innerHTML = highestEdu ? renderTierBadge(highestEdu.institution_tier) : renderTierBadge(null);
    document.getElementById('prof-sum-acad').textContent = formatYears(totalAcadYrs);
    document.getElementById('prof-sum-prof').textContent = formatYears(totalProfYrs);
    document.getElementById('prof-sum-pubs').textContent = formatCount(pubs.length);

    // 10.3 Left: Score Breakdown
    document.getElementById('prof-breakdown-total').textContent = `${formatScore(s.final_score)} / 100`;
    const breakdownItems = [
        { label: 'Education', val: Number(s.education_score || 0) * 100, cls: 'fill-blue' },
        { label: 'Research Publications', val: Number(s.publication_score || 0) * 100, cls: 'fill-teal' },
        { label: 'Academic Experience', val: Number(s.academic_experience_score || 0) * 100, cls: 'fill-purple' },
        { label: 'Professional Experience', val: Number(s.industry_experience_score || 0) * 100, cls: 'fill-gold' },
    ];
    document.getElementById('prof-score-breakdown').innerHTML = breakdownItems.map(item => `
        <div>
            <div class="breakdown-row-top">
                <span>${item.label}</span>
                <strong>${formatScore(item.val)} / 100</strong>
            </div>
            <div class="progress-track" style="height: 8px;">
                <div class="progress-fill ${item.cls}" style="width: ${Math.max(0, Math.min(100, item.val))}%;"></div>
            </div>
        </div>
    `).join('');

    // 10.3 Right: Eligibility Evaluation (uses exact backend reasons — never recalculates)
    const eligBadge = document.getElementById('prof-elig-badge');
    eligBadge.className = s.eligible ? 'status-badge status-shortlisted' : 'status-badge status-ineligible';
    eligBadge.innerHTML = s.eligible
        ? `<i class="fa-solid fa-check" aria-hidden="true"></i> Eligible`
        : `<i class="fa-solid fa-circle-xmark" aria-hidden="true"></i> Ineligible`;

    const eligContainer = document.getElementById('prof-eligibility-list');
    eligContainer.innerHTML = '';
    const reasons = Array.isArray(s.reasons) ? s.reasons : [];
    if (reasons.length === 0) {
        eligContainer.innerHTML = `<p class="exp-empty">No evaluation reasons recorded.</p>`;
    } else {
        reasons.forEach(r => {
            const text = String(r || '');
            const lower = text.toLowerCase();
            let stateClass = 'elig-pass';
            let icon = 'fa-circle-check';
            let label = 'Evaluation Note';

            if (lower.includes('human review') || lower.includes('uncertain')) {
                stateClass = 'elig-warn';
                icon = 'fa-triangle-exclamation';
                label = 'Manual Review';
            } else if (lower.includes('not matched') || lower.includes('not met') || lower.includes('not accepted') || lower.includes('not found') || lower.startsWith('not shortlisted')) {
                stateClass = 'elig-fail';
                icon = 'fa-circle-xmark';
                if (lower.includes('degree')) label = 'Degree';
                else if (lower.includes('specialization')) label = 'Specialization';
                else if (lower.includes('experience')) label = 'Experience';
                else if (lower.includes('publication')) label = 'Publications';
                else label = 'Shortlisting Decision';
            } else if (lower.includes('degree')) {
                label = 'Degree';
            } else if (lower.includes('specialization')) {
                label = 'Specialization';
            } else if (lower.includes('experience')) {
                label = 'Experience';
            } else if (lower.includes('publication')) {
                label = 'Publications';
            } else if (lower.includes('shortlisted')) {
                label = 'Shortlisting Decision';
            }

            const div = document.createElement('div');
            div.className = `elig-item ${stateClass}`;
            div.innerHTML = `
                <i class="fa-solid ${icon} elig-icon" aria-hidden="true"></i>
                <div>
                    <div class="elig-title">${escapeHtml(label)}</div>
                    <div class="elig-text">${escapeHtml(text)}</div>
                </div>
            `;
            eligContainer.appendChild(div);
        });
    }

    // 10.4 Educational Qualifications (all records)
    const eduList = Array.isArray(cand.education) ? cand.education : [];
    document.getElementById('prof-edu-count').textContent = formatCount(eduList.length);
    const tbodyEdu = document.getElementById('prof-tbody-education');
    tbodyEdu.innerHTML = '';
    if (eduList.length === 0) {
        tbodyEdu.innerHTML = `<tr><td colspan="6" class="table-state">No education records available.</td></tr>`;
    } else {
        eduList.forEach(e => {
            const isTop = highestEdu && e === highestEdu;
            const tr = document.createElement('tr');
            if (isTop) tr.className = 'edu-row-highest';
            tr.innerHTML = `
                <td data-label="Level"><strong>${escapeHtml(e.qualification_type || 'N/A')}</strong></td>
                <td data-label="Degree">${escapeHtml(e.degree || 'N/A')}${isTop ? '<span class="edu-highest-tag"><i class="fa-solid fa-star" aria-hidden="true"></i> Highest</span>' : ''}</td>
                <td data-label="Specialization">${escapeHtml(e.stream || 'N/A')}</td>
                <td data-label="University">${escapeHtml(e.university || 'N/A')}</td>
                <td data-label="Year" class="col-yr">${escapeHtml(e.year || 'N/A')}</td>
                <td data-label="Tier" class="col-tier">${renderTierBadge(e.institution_tier)}</td>
            `;
            tbodyEdu.appendChild(tr);
        });
    }

    // 10.5 Professional & Teaching Experience
    document.getElementById('prof-exp-total-badge').textContent = formatYears(totalProfYrs);
    const profContainer = document.getElementById('prof-list-professional');
    profContainer.innerHTML = '';
    if (profs.length === 0) {
        profContainer.innerHTML = `<p class="exp-empty">No professional or teaching experience records listed.</p>`;
    } else {
        profs.forEach(item => {
            const org = item.institution || item.organization || item.company_name || 'N/A';
            const card = document.createElement('div');
            card.className = 'exp-entry exp-entry-prof';
            card.innerHTML = `
                <div class="exp-entry-top">
                    <div>
                        <div class="exp-role">${escapeHtml(item.role || item.job_title || 'N/A')}</div>
                        <div class="exp-org">${escapeHtml(org)}</div>
                    </div>
                    ${renderTierBadge(item.institution_tier)}
                </div>
                <div class="exp-meta-row">
                    <span><i class="fa-regular fa-calendar" aria-hidden="true"></i> ${escapeHtml(item.start_date || 'N/A')} – ${escapeHtml(item.end_date || 'N/A')}</span>
                    <span><i class="fa-regular fa-clock" aria-hidden="true"></i> ${escapeHtml(formatYears(item.duration_years))}</span>
                </div>
            `;
            profContainer.appendChild(card);
        });
    }

    // 10.6 Academic & Research Experience
    document.getElementById('prof-acad-total-badge').textContent = formatYears(totalAcadYrs);
    const acadContainer = document.getElementById('prof-list-academic');
    acadContainer.innerHTML = '';
    if (acads.length === 0) {
        acadContainer.innerHTML = `<p class="exp-empty">No academic or research experience records listed.</p>`;
    } else {
        acads.forEach(item => {
            const org = item.institution || item.organization || 'N/A';
            const card = document.createElement('div');
            card.className = 'exp-entry exp-entry-acad';
            card.innerHTML = `
                <div class="exp-entry-top">
                    <div>
                        <div class="exp-role">${escapeHtml(item.role || item.job_title || 'N/A')}</div>
                        <div class="exp-org">${escapeHtml(org)}</div>
                    </div>
                    ${renderTierBadge(item.institution_tier)}
                </div>
                <div class="exp-meta-row">
                    <span><i class="fa-regular fa-calendar" aria-hidden="true"></i> ${escapeHtml(item.start_date || 'N/A')} – ${escapeHtml(item.end_date || 'N/A')}</span>
                    <span><i class="fa-regular fa-clock" aria-hidden="true"></i> ${escapeHtml(formatYears(item.duration_years))}</span>
                </div>
            `;
            acadContainer.appendChild(card);
        });
    }

    // 10.7 Research Publications (ALL records, never truncated)
    document.getElementById('prof-pub-count').textContent = formatCount(pubs.length);
    const inWindowCount = pubs.filter(pb => pb.in_publication_window === true).length;
    document.getElementById('prof-pub-meta').innerHTML = `
        <span>Total: <strong>${formatCount(pubs.length)}</strong></span>
        <span>·</span>
        <span>In evaluation window: <strong>${formatCount(inWindowCount)}</strong></span>
        <span>·</span>
        <span>Publication Score: <strong>${formatScore(Number(s.publication_score || 0) * 100)} / 100</strong></span>
    `;

    const tbodyPub = document.getElementById('prof-tbody-publications');
    tbodyPub.innerHTML = '';
    if (pubs.length === 0) {
        tbodyPub.innerHTML = `<tr><td colspan="5" class="table-state">No research publications extracted for this candidate.</td></tr>`;
    } else {
        pubs.forEach(pub => {
            const ptype = String(pub.publication_type || 'other').toLowerCase().trim();
            const safeClass = ['journal', 'conference', 'book', 'book_chapter', 'patent', 'other'].includes(ptype) ? ptype : 'other';
            const typeLabel = ptype.replace(/_/g, ' ');
            const tr = document.createElement('tr');
            tr.innerHTML = `
                <td data-label="Type"><span class="ptype-badge ptype-${safeClass}">${escapeHtml(typeLabel)}</span></td>
                <td data-label="Title">${escapeHtml(pub.publication_name || 'N/A')}</td>
                <td data-label="Venue">${escapeHtml(pub.venue_name || 'N/A')}</td>
                <td data-label="Year" class="col-yr">${pub.publication_year ? escapeHtml(String(pub.publication_year)) : 'N/A'}</td>
                <td data-label="Tier" class="col-tier">${renderTierBadge(pub.venue_tier)}</td>
            `;
            tbodyPub.appendChild(tr);
        });
    }

    switchView('candidateProfile', { scrollTo: 0 });
}

// --------------------------------------------------------------------------
// 6. RESUME PREVIEW LIMITATION MODAL & REPORT DOWNLOAD
// --------------------------------------------------------------------------
function setupResumeInfoModal() {
    const closeBtn = document.getElementById('btn-close-resume-info');
    const okBtn = document.getElementById('btn-ok-resume-info');
    const backdrop = document.getElementById('modal-resume-info');
    if (closeBtn) closeBtn.addEventListener('click', closeResumeInfoModal);
    if (okBtn) okBtn.addEventListener('click', closeResumeInfoModal);
    if (backdrop) {
        backdrop.addEventListener('click', (e) => {
            if (e.target === backdrop) closeResumeInfoModal();
        });
    }
}

function openResumeInfoModal(filename) {
    const nameEl = document.getElementById('resume-info-filename');
    if (nameEl) nameEl.textContent = filename || 'this resume';
    const modal = document.getElementById('modal-resume-info');
    if (modal) modal.classList.remove('hidden');
}

function closeResumeInfoModal() {
    const modal = document.getElementById('modal-resume-info');
    if (modal) modal.classList.add('hidden');
}

function downloadSessionReport() {
    if (!currentSessionId) return;
    window.location.href = `${API_BASE}/sessions/${currentSessionId}/report?format=csv`;
}

// --------------------------------------------------------------------------
// HELPERS
// --------------------------------------------------------------------------
function showToast(message, type = 'info') {
    const container = document.getElementById('toast-container');
    if (!container) return;
    const toast = document.createElement('div');
    toast.className = `toast-item toast-${type}`;
    const icon = type === 'error'
        ? 'fa-circle-exclamation'
        : (type === 'success' ? 'fa-circle-check' : 'fa-circle-info');
    toast.innerHTML = `<i class="fa-solid ${icon}" aria-hidden="true"></i> <span>${escapeHtml(message)}</span>`;
    container.appendChild(toast);
    setTimeout(() => toast.remove(), 4000);
}

function escapeHtml(str) {
    if (str === null || str === undefined) return '';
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
        clearTimeout(timeout);
        timeout = setTimeout(() => func(...args), wait);
    };
}
