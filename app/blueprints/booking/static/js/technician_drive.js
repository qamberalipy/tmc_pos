const { createApp } = Vue;

const app = createApp({
    delimiters: ['[[', ']]'],
    data() {
        const isTech = (typeof IS_TECHNICIAN !== 'undefined' && IS_TECHNICIAN);
        const isLimited = (typeof IS_THREE_DAY_LIMITED !== 'undefined' && IS_THREE_DAY_LIMITED) || isTech;
        const nowLocal = new Date();
        if (nowLocal.getHours() < 8) nowLocal.setDate(nowLocal.getDate() - 1);
        const fmtLocalYmd = (d) => {
            const y = d.getFullYear();
            const m = String(d.getMonth() + 1).padStart(2, '0');
            const day = String(d.getDate()).padStart(2, '0');
            return `${y}-${m}-${day}`;
        };
        const startDate = new Date(nowLocal);
        startDate.setDate(nowLocal.getDate() - (isLimited ? 2 : 30));
        
        return {
            isTechnician: isTech,
            isThreeDayLimited: isLimited,
            bookings: [],
            activeTab: 'Waiting', // 'Waiting' | 'Done'
            loadingWorklist: false,
            updatingStatus: false,
            refreshTimer: null,
            initialWorklistLoaded: false,
            knownBookingIds: new Set(),
            flashingBookingIds: [],
            flashTimers: {},
            docketArrivalNotice: null,
            docketArrivalTimer: null,
            filters: {
                from: fmtLocalYmd(startDate),
                to: fmtLocalYmd(nowLocal),
                search: ''
            },
            selectedBooking: null,
            messages: [],
            loadingChat: false,
            
            // Composer & Upload
            newMessage: '',
            drawerOpen: false,
            dragActive: false,
            dragCounter: 0,
            dragHoverBookingId: null,
            dragHoverTimer: null,
            pendingMediaUploads: [],
            uppyInstance: null,
            sending: false,

            // Films Panel
            filmsOpen: false,
            savingFilms: false,
            filmsForm: {
                tests: [],
                testId: '',
                changedFilms: '',
                cause: 'Extra',
                reason: '',
                grandTotalFilms: 0
            },

            // Direct Phone Camera Inventory QR Scanner
            qrModalOpen: false,
            qrCameraRunning: false,

            // In-chat image lightbox
            previewMedia: null,
            previewZoomed: false,
            qrScannerInst: null,
            qrLoadingLookup: false,
            qrSubmitting: false,
            qrUnit: null,
            qrNote: '',
            qrErrorMsg: '',
            qrSuccessMsg: '',
            qrShowManual: false,
            qrManualCode: ''
        };
    },
    computed: {
        waitingBookings() {
            // Strict FIFO calling queue: oldest patient first (#1, #2, #3...) so newest booking lands last
            return (this.bookings || [])
                .filter(b => (b.tech_work_status || 'Waiting') !== 'Attended')
                .slice()
                .sort((a, b) => {
                    const ta = a.created_at ? Date.parse(a.created_at) : 0;
                    const tb = b.created_at ? Date.parse(b.created_at) : 0;
                    if (ta !== tb) return ta - tb;
                    return (Number(a.booking_id || a.id) || 0) - (Number(b.booking_id || b.id) || 0);
                });
        },
        attendedBookings() {
            return (this.bookings || []).filter(b => (b.tech_work_status || 'Waiting') === 'Attended');
        },
        filteredBookings() {
            return this.activeTab === 'Attended' ? this.attendedBookings : this.waitingBookings;
        },
        groupedFilteredBookings() {
            const list = this.filteredBookings || [];
            if (!list.length) return [];

            const fmtYmd = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
            const now = new Date();
            const todayLd = new Date(now);
            if (now.getHours() < 8) todayLd.setDate(todayLd.getDate() - 1);
            const yestLd = new Date(todayLd);
            yestLd.setDate(todayLd.getDate() - 1);
            const todayKey = fmtYmd(todayLd);
            const yestKey = fmtYmd(yestLd);

            const formatDayLabel = (key) => {
                if (!key || key === 'unknown') return 'Other';
                const parts = key.split('-').map(Number);
                if (parts.length !== 3 || parts.some(isNaN)) return key;
                const d = new Date(parts[0], parts[1] - 1, parts[2]);
                const niceDate = d.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' });
                if (key === todayKey) return `Today — ${niceDate}`;
                if (key === yestKey) return `Yesterday — ${niceDate}`;
                return niceDate;
            };

            const groups = [];
            const groupMap = {};
            list.forEach(b => {
                let key = b.lab_date;
                if (!key && b.created_at) {
                    const dt = new Date(b.created_at);
                    if (!isNaN(dt.getTime())) {
                        const ld = new Date(dt);
                        if (dt.getHours() < 8) ld.setDate(ld.getDate() - 1);
                        key = fmtYmd(ld);
                    }
                }
                key = key || 'unknown';
                if (!groupMap[key]) {
                    groupMap[key] = { key, label: formatDayLabel(key), items: [] };
                    groups.push(groupMap[key]);
                }
                groupMap[key].items.push(b);
            });
            groups.sort((a, b) => {
                if (a.key === 'unknown') return 1;
                if (b.key === 'unknown') return -1;
                return b.key.localeCompare(a.key);
            });
            return groups;
        },
        groupedMessages() {
            if (!this.messages || this.messages.length === 0) return [];
            
            const groups = [];
            let currentGroup = null;
            let lastDateLabel = null;

            this.messages.forEach(msg => {
                const dateObj = new Date(msg.created_at);
                const dateLabel = this.formatDateSeparator(dateObj);
                
                if (dateLabel !== lastDateLabel) {
                    currentGroup = { dateLabel: dateLabel, messages: [] };
                    groups.push(currentGroup);
                    lastDateLabel = dateLabel;
                }
                
                // Add computed properties to the message for UI
                msg.is_own = (msg.user_id && msg.user_id === INTERNAL_USER_ID) || msg.is_optimistic;
                msg.senderName = msg.user_name || 'System';
                msg.initial = msg.senderName.charAt(0).toUpperCase();
                msg.timeLabel = dateObj.toLocaleString([], { hour: '2-digit', minute:'2-digit', second: '2-digit' });
                msg.safeText = (msg.message || '').replace(/\n/g, '<br>');
                
                currentGroup.messages.push(msg);
            });
            return groups;
        },
        currentTestFilms() {
            if (!this.filmsForm.testId) return 0;
            const t = this.filmsForm.tests.find(x => x.test_id == this.filmsForm.testId);
            return t ? (t.films_used || 0) : 0;
        },
        newTotalFilms() {
            return this.filmsForm.grandTotalFilms + (Number(this.filmsForm.changedFilms) || 0);
        }
    },
    methods: {
        clearSearch() {
            this.filters.search = '';
            this.fetchWorklist(false);
        },
        applyDateFilter() {
            this.filters.search = '';
            this.fetchWorklist(false);
        },
        fetchWorklist(silent = false) {
            if (!silent) this.loadingWorklist = true;
            const searchClean = (this.filters.search || '').trim();
            const params = new URLSearchParams();
            // For Admin without search, send chosen dates; for technicians & staff, backend enforces last 3 days (or all dates on search)
            if (!this.isThreeDayLimited && !searchClean) {
                params.append('from_date', this.filters.from);
                params.append('to_date', this.filters.to);
            }
            if (searchClean) params.append('search', searchClean);
            
            // Handle deep linking on first load
            const urlParams = new URLSearchParams(window.location.search);
            const deepLinkId = urlParams.get('booking_id');
            if (deepLinkId && !this.__deepLinkHandled) {
                params.append('booking_id', deepLinkId);
            }

            axios.get(`${APP_BASE_URL}/booking/technician-drive/list?${params.toString()}`)
                .then(res => {
                    const list = (res.data.data || res.data || []).map(b => ({
                        ...b,
                        tech_work_status: ((b.tech_work_status === 'Done' || b.tech_work_status === 'Attended') ? 'Attended' : 'Waiting')
                    }));

                    // Detect newly arrived Waiting patients (persisted across tab refreshes in sessionStorage)
                    if (!this.initialWorklistLoaded) {
                        let storedIds = null;
                        try {
                            const raw = sessionStorage.getItem('tmc_tech_known_ids');
                            if (raw) {
                                const parsed = JSON.parse(raw);
                                if (Array.isArray(parsed)) storedIds = new Set(parsed.map(String));
                            }
                        } catch (_) {}

                        if (storedIds && !searchClean) {
                            this.knownBookingIds = storedIds;
                            const newWaiting = list.filter(b =>
                                b.tech_work_status !== 'Attended'
                                && !this.knownBookingIds.has(String(b.booking_id || b.id))
                            );
                            list.forEach(b => this.knownBookingIds.add(String(b.booking_id || b.id)));
                            if (newWaiting.length > 0) {
                                this.triggerNewPatientAlert(newWaiting);
                            }
                        } else {
                            list.forEach(b => this.knownBookingIds.add(String(b.booking_id || b.id)));
                        }
                        this.initialWorklistLoaded = true;
                    } else if (!searchClean) {
                        const newWaiting = list.filter(b =>
                            b.tech_work_status !== 'Attended'
                            && !this.knownBookingIds.has(String(b.booking_id || b.id))
                        );
                        list.forEach(b => this.knownBookingIds.add(String(b.booking_id || b.id)));
                        if (newWaiting.length > 0) {
                            this.triggerNewPatientAlert(newWaiting);
                        }
                    } else {
                        list.forEach(b => this.knownBookingIds.add(String(b.booking_id || b.id)));
                    }

                    try {
                        sessionStorage.setItem('tmc_tech_known_ids', JSON.stringify(Array.from(this.knownBookingIds).slice(-300)));
                    } catch (_) {}

                    this.bookings = list;

                    // If actively searching and current tab has 0 matches while the other tab has matches, auto-switch tab so user immediately sees the searched patient
                    if (!silent && searchClean && this.bookings.length > 0) {
                        if (this.activeTab === 'Waiting' && this.waitingBookings.length === 0 && this.attendedBookings.length > 0) {
                            this.activeTab = 'Attended';
                        } else if (this.activeTab === 'Attended' && this.attendedBookings.length === 0 && this.waitingBookings.length > 0) {
                            this.activeTab = 'Waiting';
                        }
                    }

                    // Keep the currently open patient docket pinned & synced without ever closing it
                    if (this.selectedBooking) {
                        const selId = String(this.selectedBooking.booking_id || this.selectedBooking.id);
                        const refreshed = this.bookings.find(r => String(r.booking_id || r.id) === selId);
                        if (refreshed) {
                            this.selectedBooking = refreshed;
                        }
                    }

                    if (deepLinkId && !this.__deepLinkHandled) {
                        this.__deepLinkHandled = true;
                        const match = this.bookings.find(r => String(r.booking_id || r.id) === String(deepLinkId));
                        if (match) {
                            this.activeTab = match.tech_work_status === 'Attended' ? 'Attended' : 'Waiting';
                            this.selectBooking(match);
                            urlParams.delete('booking_id');
                            history.replaceState({}, '', `${location.pathname}${urlParams.toString() ? '?' + urlParams : ''}`);
                        }
                    }
                })
                .catch(err => {
                    console.error('Error fetching worklist:', err);
                    if (!silent) this.showToast('error', 'Failed to load worklist.');
                })
                .finally(() => {
                    if (!silent) this.loadingWorklist = false;
                });
        },
        selectBooking(booking) {
            // Only switch/reset docket when another patient's card is clicked
            const prevId = this.selectedBooking ? String(this.selectedBooking.booking_id || this.selectedBooking.id) : null;
            const nextId = String(booking.booking_id || booking.id);
            this.selectedBooking = booking;
            document.body.classList.add('mobile-workspace-active');

            if (prevId !== nextId) {
                this.resetUploadState();
                this.newMessage = '';
                this.filmsOpen = false;
                this.fetchChat();
            }

            // Pre-initialize Uppy in background so it's ready for instant drop without opening drawer first
            this.$nextTick(() => {
                if (!this.uppyInstance) {
                    this.initUppy();
                }
            });
        },
        async setWorkStatus(newStatus) {
            if (!this.selectedBooking || this.updatingStatus) return;
            const targetId = this.selectedBooking.booking_id || this.selectedBooking.id;
            this.updatingStatus = true;
            try {
                const res = await axios.patch(`${APP_BASE_URL}/booking/api/v1/bookings/${targetId}/tech-status`, {
                    status: newStatus
                });
                const d = res.data || {};
                const finalStatus = ((d.tech_work_status === 'Done' || d.tech_work_status === 'Attended') ? 'Attended' : 'Waiting');
                const doneAt = d.tech_done_at || null;
                const doneByName = d.tech_done_by_name || null;

                // Update card in list AND keep open docket pinned
                const match = this.bookings.find(b => String(b.booking_id || b.id) === String(targetId));
                if (match) {
                    match.tech_work_status = finalStatus;
                    match.tech_done_at = doneAt;
                    match.tech_done_by_name = doneByName;
                }
                this.selectedBooking.tech_work_status = finalStatus;
                this.selectedBooking.tech_done_at = doneAt;
                this.selectedBooking.tech_done_by_name = doneByName;

                this.showToast(
                    'success',
                    finalStatus === 'Attended'
                        ? 'Patient card moved to Attended (docket kept open).'
                        : 'Patient card moved back to Waiting.'
                );
            } catch (err) {
                console.error('Failed to update work status:', err);
                this.showToast('error', err.response?.data?.error || 'Failed to update status.');
            } finally {
                this.updatingStatus = false;
            }
        },
        closeMobileWorkspace() {
            this.selectedBooking = null;
            this.drawerOpen = false;
            if (this.uppyInstance) {
                try { this.uppyInstance.close(); } catch (_) {}
                this.uppyInstance = null;
            }
            document.body.classList.remove('mobile-workspace-active');
        },
        fetchChat() {
            if (!this.selectedBooking) return;
            const targetId = this.selectedBooking.booking_id || this.selectedBooking.id;
            
            this.loadingChat = true;
            this.messages = [];
            
            axios.get(`${APP_BASE_URL}/booking/api/v1/bookings/${targetId}/chat`)
                .then(res => {
                    this.messages = res.data.messages || [];
                    this.scrollToBottom();
                })
                .catch(err => {
                    console.error('Failed to load chat:', err);
                    this.showToast('error', err.response?.data?.error || 'Failed to load comments.');
                })
                .finally(() => {
                    this.loadingChat = false;
                });
        },
        scrollToBottom() {
            this.$nextTick(() => {
                const box = this.$refs.chatHistoryBox;
                if (box) {
                    box.scrollTop = box.scrollHeight;
                }
            });
        },
        handleKeydown(e) {
            if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                this.sendMessage();
            }
        },
        async sendMessage() {
            if (!this.selectedBooking || this.sending) return;
            const txt = this.newMessage.trim();
            if (!txt && this.pendingMediaUploads.length === 0) return;
            
            const targetId = this.selectedBooking.booking_id || this.selectedBooking.id;
            this.sending = true;
            
            // Optimistic UI append
            const tempId = 'temp_' + Date.now();
            const optimisticMsg = {
                client_id: tempId,
                message: txt,
                media: [...this.pendingMediaUploads],
                created_at: new Date().toISOString(),
                user_name: 'You',
                user_id: INTERNAL_USER_ID,
                is_optimistic: true,
                pending: true
            };
            this.messages.push(optimisticMsg);
            this.scrollToBottom();
            
            // Save payload
            const payloadMedia = [...this.pendingMediaUploads];
            this.newMessage = '';
            this.resetUploadState();

            try {
                const wasWaiting = (this.selectedBooking.tech_work_status || 'Waiting') !== 'Attended';
                const res = await axios.post(`${APP_BASE_URL}/booking/api/v1/bookings/${targetId}/chat`, {
                    message: txt,
                    media: payloadMedia,
                    mark_done: true
                });

                // Move card from Waiting -> Attended while keeping this patient's docket open!
                const rawSt = res.data?.tech_work_status || 'Attended';
                const newStatus = (rawSt === 'Done' || rawSt === 'Attended') ? 'Attended' : 'Waiting';
                const doneAt = res.data?.tech_done_at || this.selectedBooking.tech_done_at || null;
                const match = this.bookings.find(b => String(b.booking_id || b.id) === String(targetId));
                if (match) {
                    match.tech_work_status = newStatus;
                    match.tech_done_at = doneAt;
                    match.has_comments = true;
                }
                if (this.selectedBooking && String(this.selectedBooking.booking_id || this.selectedBooking.id) === String(targetId)) {
                    this.selectedBooking.tech_work_status = newStatus;
                    this.selectedBooking.tech_done_at = doneAt;
                }
                if (wasWaiting && newStatus === 'Attended') {
                    this.showToast('success', 'Submitted — patient card moved to Attended (docket kept open).');
                }

                // Refresh to get actual IDs and correct timestamps
                this.fetchChat();
            } catch (error) {
                console.error("Failed to send message:", error);
                this.showToast('error', 'Failed to send message.');
                // Remove optimistic message on failure
                this.messages = this.messages.filter(m => m.client_id !== tempId);
                // Restore state (simplified, assumes user might retry)
                this.newMessage = txt;
                this.pendingMediaUploads = payloadMedia;
            } finally {
                this.sending = false;
            }
        },
        
        // --- Date Formatters ---
        formatShortTime(dateStr) {
            if (!dateStr) return '';
            const d = new Date(dateStr);
            return d.toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute:'2-digit', second: '2-digit' });
        },
        
        // --- Visual Helpers ---
        getCleanInitials(name) {
            if (!name) return 'U';
            // Strip out common titles
            const cleanName = name.replace(/\b(Mr\.|Mrs\.|Ms\.|Dr\.)\s+/gi, '').trim();
            const words = cleanName.split(/\s+/);
            let initials = '';
            if (words.length > 0) initials += words[0].charAt(0);
            if (words.length > 1) initials += words[1].charAt(0);
            return initials.toUpperCase() || 'U';
        },
        getAvatarColor(name) {
            if (!name) return 'var(--bs-secondary)';
            let hash = 0;
            for (let i = 0; i < name.length; i++) {
                hash = name.charCodeAt(i) + ((hash << 5) - hash);
            }
            const colors = [
                'var(--bs-primary)', 'var(--bs-success)', 'var(--bs-danger)',
                'var(--bs-warning)', 'var(--bs-info)', 'var(--bs-dark)'
            ];
            return colors[Math.abs(hash) % colors.length];
        },
        
        formatDateSeparator(dateObj) {
            const today = new Date();
            const yest = new Date(); yest.setDate(yest.getDate() - 1);
            if (dateObj.toDateString() === today.toDateString()) return 'Today';
            if (dateObj.toDateString() === yest.toDateString()) return 'Yesterday';
            return dateObj.toLocaleDateString([], { month: 'short', day: 'numeric', year: 'numeric' });
        },
        
        // --- Media Helpers ---
        isImage(attachment) {
            const typeStr = (attachment.type || attachment.file_mime_type || '').toLowerCase();
            if (typeStr.includes('image')) return true;
            const ext = this.getExt(attachment).toLowerCase();
            return ['jpg', 'jpeg', 'png', 'gif', 'webp'].includes(ext);
        },
        getExt(attachment) {
            const name = attachment.name || attachment.file_name || '';
            const parts = name.split('.');
            return parts.length > 1 ? parts.pop().substring(0,3).toUpperCase() : 'DOC';
        },
        getFileExtension(attachment) {
            const rawName = (attachment && (attachment.file_name || attachment.name || attachment.url || attachment.file_url)) || '';
            const cleanPath = rawName.split('?')[0].split('#')[0];
            const dotIdx = cleanPath.lastIndexOf('.');
            if (dotIdx !== -1 && dotIdx < cleanPath.length - 1) {
                const ext = cleanPath.slice(dotIdx + 1).replace(/[^a-zA-Z0-9]/g, '').toLowerCase();
                if (ext && ext.length <= 6) return ext;
            }
            const mime = ((attachment && (attachment.file_mime_type || attachment.type)) || '').toLowerCase();
            if (mime.includes('png')) return 'png';
            if (mime.includes('webp')) return 'webp';
            if (mime.includes('gif')) return 'gif';
            if (mime.includes('pdf')) return 'pdf';
            if (mime.includes('zip')) return 'zip';
            return this.isImage(attachment || {}) ? 'jpg' : 'bin';
        },
        getPatientDownloadName(attachment) {
            const pNameRaw = (this.selectedBooking && this.selectedBooking.patient_name) ? this.selectedBooking.patient_name : 'Patient';
            const pName = String(pNameRaw).trim().replace(/[^a-zA-Z0-9]+/g, '_').replace(/^_+|_+$/g, '') || 'Patient';
            const bid = this.selectedBooking ? (this.selectedBooking.display_booking_id || this.selectedBooking.booking_id || this.selectedBooking.id || '') : '';
            const ext = this.getFileExtension(attachment);
            return bid ? `${pName}_B${bid}.${ext}` : `${pName}.${ext}`;
        },
        getDownloadUrl(attachment, usePatientName = false) {
            const rawUrl = (attachment && (attachment.url || attachment.file_url)) || '';
            if (!rawUrl) return '#';
            const origName = (attachment && (attachment.file_name || attachment.name)) || '';
            const fname = (usePatientName || this.isImage(attachment || {}))
                ? this.getPatientDownloadName(attachment)
                : (origName || this.getPatientDownloadName(attachment));
            return `${APP_BASE_URL}/uploads/api/file/download?url=${encodeURIComponent(rawUrl)}&filename=${encodeURIComponent(fname)}`;
        },
        openImagePreview(attachment) {
            const rawUrl = (attachment && (attachment.url || attachment.file_url)) || '';
            if (!rawUrl) return;
            this.previewZoomed = false;
            this.previewMedia = {
                url: rawUrl,
                downloadName: this.getPatientDownloadName(attachment),
                downloadUrl: this.getDownloadUrl(attachment, true)
            };
        },
        closeImagePreview() {
            this.previewMedia = null;
            this.previewZoomed = false;
        },
        truncate(str, len) {
            if (!str) return '';
            return str.length > len ? str.substring(0, len-3) + '...' : str;
        },
        
        // --- Uppy Integration & Drag/Drop ---
        _isFileDrag(e) {
            return Boolean(
                e && e.dataTransfer && e.dataTransfer.types &&
                Array.from(e.dataTransfer.types).includes('Files')
            );
        },
        handleCardDragEnter(e, booking) {
            if (!this._isFileDrag(e)) return;
            const bid = String(booking.booking_id || booking.id);
            if (this.dragHoverBookingId !== bid) {
                if (this.dragHoverTimer) {
                    clearTimeout(this.dragHoverTimer);
                    this.dragHoverTimer = null;
                }
                this.dragHoverBookingId = bid;
                const currentSel = this.selectedBooking ? String(this.selectedBooking.booking_id || this.selectedBooking.id) : null;
                if (currentSel !== bid) {
                    this.dragHoverTimer = setTimeout(() => {
                        this.dragHoverTimer = null;
                        if (this.dragHoverBookingId === bid) {
                            this.selectBooking(booking);
                        }
                    }, 220);
                }
            }
        },
        handleCardDragOver(e, booking) {
            if (!this._isFileDrag(e)) return;
            if (e.dataTransfer) {
                e.dataTransfer.dropEffect = 'copy';
            }
            const bid = String(booking.booking_id || booking.id);
            if (this.dragHoverBookingId !== bid) {
                this.handleCardDragEnter(e, booking);
            }
        },
        handleCardDragLeave(e, booking) {
            if (e.currentTarget && e.relatedTarget && e.currentTarget.contains(e.relatedTarget)) {
                return;
            }
            const bid = String(booking.booking_id || booking.id);
            if (this.dragHoverBookingId === bid) {
                this.dragHoverBookingId = null;
            }
            if (this.dragHoverTimer) {
                clearTimeout(this.dragHoverTimer);
                this.dragHoverTimer = null;
            }
        },
        handleCardFileDrop(e, booking) {
            const rawFiles = e.dataTransfer ? Array.from(e.dataTransfer.files || []) : [];
            if (this.dragHoverTimer) {
                clearTimeout(this.dragHoverTimer);
                this.dragHoverTimer = null;
            }
            this.dragHoverBookingId = null;
            this.selectBooking(booking);
            if (rawFiles.length > 0) {
                this._enqueueDroppedFiles(rawFiles);
            }
        },
        handleDragEnter(e) {
            if (!this._isFileDrag(e)) return;
            this.dragCounter = (this.dragCounter || 0) + 1;
            this.dragActive = true;
        },
        handleDragOver(e) {
            if (e.dataTransfer) {
                e.dataTransfer.dropEffect = 'copy';
            }
            this.dragActive = true;
        },
        handleDragLeave(e) {
            this.dragCounter = (this.dragCounter || 1) - 1;
            if (this.dragCounter <= 0) {
                this.dragCounter = 0;
                this.dragActive = false;
            }
        },
        _enqueueDroppedFiles(rawFiles) {
            if (!rawFiles || rawFiles.length === 0) return;

            // Auto-open + panel drawer so staff can see live uploading progress and successful attachment
            this.drawerOpen = true;

            this.$nextTick(() => {
                if (!this.uppyInstance) {
                    this.initUppy();
                }
                if (!this.uppyInstance) return;

                rawFiles.forEach(file => {
                    try {
                        const uniqueId = `drop_${Date.now()}_${Math.random().toString(36).substring(2, 7)}_${file.name}`;
                        this.uppyInstance.addFile({
                            id: uniqueId,
                            name: file.name,
                            type: file.type,
                            data: file
                        });
                    } catch (err) {
                        console.warn('Uppy addFile error:', err);
                        try {
                            this.uppyInstance.addFile({
                                name: file.name,
                                type: file.type,
                                data: file
                            });
                        } catch (err2) {
                            console.error('Uppy addFile fallback error:', err2);
                        }
                    }
                });
            });
        },
        handleFileDrop(e) {
            this.dragCounter = 0;
            this.dragActive = false;

            // Extract dropped File objects synchronously before browser clears event dataTransfer
            const rawFiles = e.dataTransfer ? Array.from(e.dataTransfer.files || []) : [];
            this._enqueueDroppedFiles(rawFiles);
        },
        toggleAttachmentDrawer() {
            this.drawerOpen = !this.drawerOpen;
            if (this.drawerOpen) {
                this.$nextTick(() => {
                    this.initUppy();
                });
            }
        },
        triggerQuickCamera() {
            if (this.$refs.quickCameraInput) {
                this.$refs.quickCameraInput.value = '';
                this.$refs.quickCameraInput.click();
            }
        },
        triggerQuickFiles() {
            if (this.$refs.quickFileInput) {
                this.$refs.quickFileInput.value = '';
                this.$refs.quickFileInput.click();
            }
        },
        handleQuickFileInput(e) {
            const files = e && e.target && e.target.files ? Array.from(e.target.files) : [];
            if (files.length > 0) {
                this._enqueueDroppedFiles(files);
            }
            if (e && e.target) e.target.value = '';
        },
        resetUploadState() {
            this.pendingMediaUploads = [];
            this.drawerOpen = false;
            if (this.uppyInstance) {
                this.uppyInstance.cancelAll();
            }
        },
        initUppy() {
            const mountingNode = document.getElementById('uppyDashboardContainer');
            if (!mountingNode) return;
            if (this.uppyInstance && mountingNode.children.length > 0) return;
            if (this.uppyInstance) {
                try { this.uppyInstance.close(); } catch (_) {}
                this.uppyInstance = null;
            }

            this.uppyInstance = new Uppy.Uppy({
                restrictions: { maxFileSize: 3221225472 },
                autoProceed: true 
            })
            .use(Uppy.Dashboard, {
                target: mountingNode, inline: true, height: 260, 
                showProgressDetails: true, hideUploadButton: true,
                theme: 'light', proudlyDisplayPoweredByUppy: false
            })
            .use(Uppy.Webcam, {
                target: Uppy.Dashboard, modes: ['video-audio', 'video-only', 'audio-only', 'picture'],
                mirror: true, facingMode: 'environment'
            })
            .use(Uppy.AwsS3Multipart, {
                limit: 4,
                createMultipartUpload(file) {
                    return axios.post(UPLOAD_API_INIT, {
                        filename: file.name, content_type: file.type, target_folder: 'technician_workspace'
                    }).then(res => ({ uploadId: res.data.upload_id, key: res.data.file_key }));
                },
                signPart(file, partData) {
                    return axios.post(UPLOAD_API_CHUNK, {
                        file_key: partData.key, upload_id: partData.uploadId,
                        total_parts: 1, partNumber: partData.partNumber
                    }).then(res => ({ url: res.data.urls[0].url }));
                },
                completeMultipartUpload(file, uploadData) {
                    return axios.post(UPLOAD_API_COMPLETE, {
                        file_key: uploadData.key, upload_id: uploadData.uploadId, parts: uploadData.parts
                    }).then(res => ({ location: res.data.file_url }));
                },
                abortMultipartUpload(file, opts) { return Promise.resolve(); }
            });

            this.uppyInstance.on('file-added', () => {
                this.drawerOpen = true;
            });

            this.uppyInstance.on('upload', () => {
                this.drawerOpen = true;
            });

            this.uppyInstance.on('upload-success', (file, response) => {
                this.drawerOpen = true;
                const exists = this.pendingMediaUploads.some(m => m.id === file.id || m.file_url === response.body.location);
                if (!exists) {
                    this.pendingMediaUploads.push({
                        id: file.id,
                        file_url: response.body.location, 
                        file_name: file.name,
                        file_mime_type: file.type, 
                        file_size_bytes: file.size
                    });
                }
            });
        },
        removePendingMedia(fileId) {
            this.pendingMediaUploads = this.pendingMediaUploads.filter(m => m.id !== fileId);
            if (this.uppyInstance) this.uppyInstance.removeFile(fileId);
        },

        // --- Edit Films Modal ---
        openFilmsModal() {
            if (!this.selectedBooking) return;
            const targetId = this.selectedBooking.booking_id || this.selectedBooking.id;
            
            this.filmsForm.testId = '';
            this.filmsForm.changedFilms = '';
            this.filmsForm.reason = '';
            this.filmsForm.tests = [];
            
            if (typeof myshowLoader === 'function') myshowLoader();
            axios.get(`${APP_BASE_URL}/booking/get-films-by-booking/${targetId}`)
                .then(res => {
                    this.filmsForm.grandTotalFilms = Number(res.data.grand_total_films) || 0;
                    this.filmsForm.tests = res.data.details || [];
                    
                    this.filmsOpen = true;
                })
                .catch(err => {
                    console.error(err);
                    this.showToast('error', 'Failed to load film data.');
                })
                .finally(() => {
                    if (typeof myhideLoader === 'function') myhideLoader();
                });
        },
        saveEditFilms() {
            if (!this.filmsForm.testId) return this.showToast("error", "Please select a test.");
            const addedFilms = Number(this.filmsForm.changedFilms) || 0;
            if (addedFilms <= 0) return this.showToast("error", "Please enter a valid number of films.");
            if (!this.filmsForm.reason.trim()) return this.showToast("error", "Reason is required.");

            const targetId = this.selectedBooking.booking_id || this.selectedBooking.id;
            const payload = {
                booking_id: targetId, 
                test_id: parseInt(this.filmsForm.testId),
                films_under_test: this.currentTestFilms + addedFilms, 
                total_new_films_used: this.newTotalFilms,
                usage_type: this.filmsForm.cause, 
                reason: this.filmsForm.reason.trim()
            };

            this.savingFilms = true;
            axios.post(`${APP_BASE_URL}/booking/films/`, payload)
                .then(() => { 
                    this.showToast("success", "Film usage updated!"); 
                    this.filmsOpen = false;
                    
                    // Optionally update the local UI model for total films if shown
                    if (this.selectedBooking.total_no_of_films_used !== undefined) {
                        this.selectedBooking.total_no_of_films_used = this.newTotalFilms;
                    }
                })
                .catch(err => {
                    if (typeof handleAxiosError === 'function') handleAxiosError(err);
                    else console.error(err);
                })
                .finally(() => {
                    this.savingFilms = false;
                });
        },

        // --- Direct Phone Camera QR Scanner for Inventory ---
        openQrScannerModal() {
            this.qrModalOpen = true;
            this.qrUnit = null;
            this.qrNote = '';
            this.qrErrorMsg = '';
            this.qrSuccessMsg = '';
            this.qrShowManual = false;
            this.qrManualCode = '';
            this.$nextTick(() => {
                this.startQrCamera();
            });
        },
        async stopQrCamera() {
            if (this.qrScannerInst && this.qrCameraRunning) {
                try {
                    await this.qrScannerInst.stop();
                    await this.qrScannerInst.clear();
                } catch (e) {
                    console.warn('QR camera stop warning:', e);
                }
            }
            this.qrCameraRunning = false;
            this.qrScannerInst = null;
        },
        async startQrCamera() {
            await this.stopQrCamera();
            this.qrErrorMsg = '';
            if (typeof Html5Qrcode === 'undefined') {
                this.qrErrorMsg = 'Camera QR library failed to load. You can use Camera Photo or enter the 4-digit ID below.';
                this.qrShowManual = true;
                return;
            }
            const readerNode = document.getElementById('techQrReader');
            if (!readerNode) return;

            const qrBoxFn = (vw, vh) => {
                const s = Math.max(160, Math.min(250, Math.floor(Math.min(vw, vh) * 0.72)));
                return { width: s, height: s };
            };
            const onDecoded = async (decodedText) => {
                if (!decodedText) return;
                await this.stopQrCamera();
                this.lookupQrCode(decodedText.trim());
            };

            try {
                this.qrScannerInst = new Html5Qrcode('techQrReader');
                this.qrCameraRunning = true;
                try {
                    await this.qrScannerInst.start(
                        { facingMode: 'environment' },
                        { fps: 10, qrbox: qrBoxFn },
                        onDecoded,
                        () => {}
                    );
                } catch (primaryErr) {
                    const cams = await Html5Qrcode.getCameras();
                    if (!cams || !cams.length) throw primaryErr;
                    const rear = cams.find(c => /back|rear|environment/i.test(c.label || '')) || cams[cams.length - 1];
                    await this.qrScannerInst.start(
                        rear.id,
                        { fps: 10, qrbox: qrBoxFn },
                        onDecoded,
                        () => {}
                    );
                }
            } catch (err) {
                console.error('Direct QR camera error:', err);
                this.qrCameraRunning = false;
                this.qrErrorMsg = 'Unable to open live camera (browsers require HTTPS or localhost for live video). Use "Scan Using Phone Camera Photo" or enter the 4-digit ID below.';
                this.qrShowManual = true;
            }
        },
        triggerQrPhotoScan() {
            if (this.$refs.qrPhotoInput) {
                this.$refs.qrPhotoInput.value = '';
                this.$refs.qrPhotoInput.click();
            }
        },
        async scanQrFromPhoto(e) {
            const file = e && e.target && e.target.files ? e.target.files[0] : null;
            if (!file) return;
            if (typeof Html5Qrcode === 'undefined') {
                this.qrErrorMsg = 'QR decoder library not loaded. Please enter the 4-digit ID below.';
                return;
            }
            this.qrErrorMsg = '';
            try {
                await this.stopQrCamera();
                const fileQr = new Html5Qrcode('techQrFileReader');
                const decoded = await fileQr.scanFile(file, false);
                try { fileQr.clear(); } catch (_) {}
                if (decoded) {
                    this.lookupQrCode(String(decoded).trim());
                } else {
                    this.qrErrorMsg = 'No QR code detected in that photo. Try again closer or enter the 4-digit ID below.';
                }
            } catch (err) {
                console.error('QR photo scan error:', err);
                this.qrErrorMsg = 'Could not read a QR code from that photo. Hold steady & retry or enter the 4-digit ID below.';
                this.qrShowManual = true;
            }
        },
        async lookupQrCode(rawCode) {
            const code = (rawCode || '').trim();
            if (!code) return;
            this.qrErrorMsg = '';
            this.qrUnit = null;
            this.qrLoadingLookup = true;
            try {
                const res = await axios.get(`${APP_BASE_URL}/inventory/api/scan/lookup`, { params: { code } });
                this.qrUnit = res.data;
            } catch (err) {
                this.qrErrorMsg = err.response?.data?.error || 'Could not find that inventory QR / ID.';
                this.qrShowManual = true;
            } finally {
                this.qrLoadingLookup = false;
            }
        },
        async submitQrScanOut() {
            if (!this.qrUnit || !this.qrUnit.can_request_out || this.qrSubmitting) return;
            this.qrSubmitting = true;
            this.qrErrorMsg = '';
            try {
                const res = await axios.post(`${APP_BASE_URL}/inventory/api/scan/submit`, {
                    code: this.qrUnit.unit_code,
                    note: (this.qrNote || '').trim()
                });
                const msg = res.data?.message || 'Inventory item submitted for Admin approval.';
                this.qrSuccessMsg = msg;
                this.qrUnit = null;
                this.qrNote = '';
                this.showToast('success', msg);
            } catch (err) {
                this.qrErrorMsg = err.response?.data?.error || 'Failed to submit inventory scan-out.';
            } finally {
                this.qrSubmitting = false;
            }
        },
        rescanQr() {
            this.qrUnit = null;
            this.qrNote = '';
            this.qrErrorMsg = '';
            this.qrSuccessMsg = '';
            this.qrShowManual = false;
            this.qrManualCode = '';
            this.$nextTick(() => {
                this.startQrCamera();
            });
        },
        async closeQrScannerModal() {
            await this.stopQrCamera();
            this.qrModalOpen = false;
        },

        playNewPatientChime() {
            try {
                const AudioCtx = window.AudioContext || window.webkitAudioContext;
                if (!AudioCtx) return;
                if (!this._audioCtx || this._audioCtx.state === 'closed') {
                    this._audioCtx = new AudioCtx();
                }
                const ctx = this._audioCtx;
                if (ctx.state === 'suspended') {
                    ctx.resume().catch(() => {});
                }
                const now = ctx.currentTime;
                // Two crisp loud double-beep pairs: (A5 + D6) pause (A5 + D6)
                const beeps = [
                    { freq: 987.77, start: 0.00, dur: 0.13 },
                    { freq: 1318.51, start: 0.14, dur: 0.16 },
                    { freq: 987.77, start: 0.38, dur: 0.13 },
                    { freq: 1318.51, start: 0.52, dur: 0.22 }
                ];
                beeps.forEach(({ freq, start, dur }) => {
                    const osc = ctx.createOscillator();
                    const gain = ctx.createGain();
                    osc.type = 'triangle';
                    osc.frequency.setValueAtTime(freq, now + start);
                    gain.gain.setValueAtTime(0.001, now + start);
                    gain.gain.exponentialRampToValueAtTime(0.55, now + start + 0.015);
                    gain.gain.exponentialRampToValueAtTime(0.001, now + start + dur);
                    osc.connect(gain);
                    gain.connect(ctx.destination);
                    osc.start(now + start);
                    osc.stop(now + start + dur + 0.02);
                });
            } catch (_) {
                // Ignore if browser autoplay policy blocks sound before first user click
            }
        },
        dismissDocketArrivalNotice() {
            if (this.docketArrivalTimer) {
                clearTimeout(this.docketArrivalTimer);
                this.docketArrivalTimer = null;
            }
            this.docketArrivalNotice = null;
        },
        viewQueueFromNotice() {
            this.dismissDocketArrivalNotice();
            this.activeTab = 'Waiting';
            this.closeMobileWorkspace();
        },
        triggerNewPatientAlert(newArrivals) {
            if (!newArrivals || !newArrivals.length) return;
            this.playNewPatientChime();

            if (this.selectedBooking) {
                const sorted = newArrivals.slice().sort((a, b) => (a.queue_serial || 0) - (b.queue_serial || 0));
                const first = sorted[0];
                const serialTxt = first.queue_serial ? `#${first.queue_serial} ` : '';
                const bidTxt = first.display_booking_id || first.booking_id || first.id;
                const extraTxt = sorted.length > 1 ? ` (+${sorted.length - 1} more)` : '';
                this.docketArrivalNotice = `New patient added: ${serialTxt}${first.patient_name || 'Patient'} (B#${bidTxt})${extraTxt}`;
                if (this.docketArrivalTimer) clearTimeout(this.docketArrivalTimer);
                this.docketArrivalTimer = setTimeout(() => {
                    this.docketArrivalNotice = null;
                    this.docketArrivalTimer = null;
                }, 6000);
            }

            const arrivedIds = newArrivals.map(b => String(b.booking_id || b.id));
            arrivedIds.forEach(bid => {
                if (this.flashTimers[bid]) {
                    clearTimeout(this.flashTimers[bid]);
                }
                if (!this.flashingBookingIds.includes(bid)) {
                    this.flashingBookingIds.push(bid);
                }
                this.flashTimers[bid] = setTimeout(() => {
                    this.flashingBookingIds = this.flashingBookingIds.filter(id => id !== bid);
                    delete this.flashTimers[bid];
                }, 5000);
            });

            if (this.activeTab === 'Waiting' && arrivedIds.length > 0) {
                this.$nextTick(() => {
                    const cardEl = document.querySelector(`.worklist-item[data-booking-id="${arrivedIds[0]}"]`);
                    if (cardEl && typeof cardEl.scrollIntoView === 'function') {
                        cardEl.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
                    }
                });
            }
        },

        // --- Toasts ---
        showToast(type, message) {
            if (typeof showToastMessage === 'function') {
                showToastMessage(type, message);
            } else {
                alert(`${type.toUpperCase()}: ${message}`);
            }
        }
    },
    mounted() {
        this.__deepLinkHandled = false;
        this.fetchWorklist(false);
        this.refreshTimer = setInterval(() => {
            if (document.visibilityState === 'visible') {
                this.fetchWorklist(true);
            }
        }, 10000);
        this._escLightboxHandler = (e) => {
            if (e.key === 'Escape' && this.previewMedia) {
                this.closeImagePreview();
            }
        };
        this._visibilityHandler = () => {
            if (document.visibilityState === 'visible') {
                this.fetchWorklist(true);
            }
        };
        this._unlockAudioHandler = () => {
            try {
                const AudioCtx = window.AudioContext || window.webkitAudioContext;
                if (!AudioCtx) return;
                if (!this._audioCtx || this._audioCtx.state === 'closed') {
                    this._audioCtx = new AudioCtx();
                }
                if (this._audioCtx.state === 'suspended') {
                    this._audioCtx.resume().catch(() => {});
                }
            } catch (_) {}
        };
        document.addEventListener('pointerdown', this._unlockAudioHandler, { once: true });
        document.addEventListener('visibilitychange', this._visibilityHandler);
        document.addEventListener('keydown', this._escLightboxHandler);
    },
    beforeUnmount() {
        document.body.classList.remove('mobile-workspace-active');
        if (this.refreshTimer) clearInterval(this.refreshTimer);
        if (this.docketArrivalTimer) clearTimeout(this.docketArrivalTimer);
        Object.values(this.flashTimers || {}).forEach(t => clearTimeout(t));
        this.flashTimers = {};
        if (this._unlockAudioHandler) document.removeEventListener('pointerdown', this._unlockAudioHandler);
        if (this._visibilityHandler) document.removeEventListener('visibilitychange', this._visibilityHandler);
        if (this._escLightboxHandler) document.removeEventListener('keydown', this._escLightboxHandler);
        if (this._audioCtx && this._audioCtx.state !== 'closed') {
            try { this._audioCtx.close(); } catch (_) {}
        }
        this.stopQrCamera();
    }
});

app.mount('#techDriveApp');