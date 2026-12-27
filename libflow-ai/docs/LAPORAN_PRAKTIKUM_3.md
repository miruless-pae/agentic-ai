# LAPORAN PRAKTIKUM 3 — Guardrail, Human-in-the-Loop & Keandalan

**Mata Kuliah:** Agentic AI — D4 Teknik Informatika, Universitas Harkat Negeri
**Mahasiswa:** _(isi nama / NIM)_
**Tanggal:** _(isi tanggal)_

---

## 1. Latihan 3.1 — Menyetujui Antrean HITL

### Alur yang didokumentasikan

```
User (chat)  ─────────────►  _dispatch_tool("book_meeting_room")
                               │
                               ├── evaluate_booking_guardrail → need_hitl=True
                               │
                               └── create_pending_approval(...)
                                     ↓
                            tabel pending_approvals
                            (approval_id="AP-XXXXXX", status="PENDING")
                                     │
                                     ▼
                          UI tab Kontrol memunculkan baris
                                     │
                            Pustakawan klik "Setujui"
                                     │
                                     ▼
                    POST /api/approvals/{id}/decision
                                     │
                            resolve_pending_approval(approved=True)
                                     │
                                     ▼
                        book_room(..., bypass_approval=True)
                                     │
                                     ▼
                tabel bookings baru + status → "APPROVED"
```

### Format `approval_id`

Lihat [`app/services/library_service.py:442`](../app/services/library_service.py):
```python
approval_id = f"AP-{uuid.uuid4().hex[:6].upper()}"
```
Format: **`AP-` + 6 karakter hex huruf besar** (ruang kombinasi ~16,7 juta). Contoh pada sesi: `AP-D158B6` (approve), `AP-3A1C33` (reject dari Praktikum 1).

### Bukti eksekusi

Permintaan: *"Tolong booking ruang RM-C besok jam 9 sampai 12, 10 peserta, untuk diskusi capstone."* (NIM Raka 2301001).

Trace: `7 langkah · 33.2 dtk` → `check_room_availability` → `book_meeting_room` (status=WAITING_APPROVAL) → iterasi 3 menyusun jawaban "AP-D158B6".

![Approval pending di tab Kontrol](screenshots/latihan-3.1-approval-pending.jpg)

Klik **Setujui**, status berubah menjadi "Disetujui":

![Approval disetujui](screenshots/latihan-3.1-approval-disetujui.jpg)

### Jawaban Analisis — Mengapa `bypass_approval=True` pada `resolve_pending_approval`?

Lihat [`app/services/library_service.py:485-517`](../app/services/library_service.py). Saat Pustakawan menyetujui, backend memanggil ulang `borrow_book` atau `book_room` dengan `bypass_approval=True`.

**Alasan:**
1. **Keputusan manusia = otoritas tertinggi.** Guardrail di `book_room` (bug fix 3.2) pada dasarnya mengatakan *"jika dirinya sendiri melanggar durasi, STOP"*. Tapi di titik ini, Pustakawan sudah memutuskan SADAR untuk menerima pelanggaran. Tanpa `bypass_approval=True`, `book_room` akan kembali melempar `BusinessRuleError` dan approval tidak pernah dieksekusi (deadlock logika).
2. **Pembedaan niat.** Flag ini menandai: "panggilan ini bukan dari user biasa, tapi dari admin yang sudah tahu". Sangat jelas di audit log.
3. **Jejak pengambilan keputusan.** Baris `pending_approvals.status="APPROVED"` tetap tercatat, jadi walaupun guardrail di-bypass, kita masih bisa melacak siapa, kapan, dengan `decision_note` apa.
4. **Single code path untuk dua konteks.** Kita tidak perlu menduplikasi fungsi `book_room` jadi 2 versi (dengan/tanpa guardrail). Satu flag mencakup keduanya — DRY.

Tanpa parameter ini, jalan satu-satunya adalah menduplikasi logika SQL/PDF di `resolve_pending_approval`, yang bikin maintenance berat.

---

## 2. Latihan 3.2 — Ubah Kebijakan & Perbaiki Bug Hardcode

### Masalah lama

[`app/services/library_service.py` baris 381 (versi lama)](../app/services/library_service.py):
```python
duration = end_hour - start_hour
if not bypass_approval and (duration > 2 or member["fine_amount"] > 0):  # ← 2 hardcoded!
    raise BusinessRuleError(
        "Booking memerlukan persetujuan Pustakawan (durasi > 2 jam atau anggota memiliki denda)."
    )
```

Bahkan ketika kita mengubah `.env` `MAX_ROOM_DURATION_HOURS=3`, guardrail di `app/agent/guardrails.py` ikut berubah (karena membaca settings), **tapi** cek pertahanan terakhir di `book_room` tetap pakai angka `2`. Akibatnya: approval **disetujui**, tapi `book_room(bypass_approval=False)` yang dipanggil ulang masih melempar error "durasi > 2 jam".

### Perbaikan (SSOT — Single Source of Truth)

Sudah diterapkan. Diff kunci:

```python
# Tambahan import di library_service.py
from app.config import get_settings

# Baris 380-385 setelah perbaikan
duration = end_hour - start_hour
max_duration = get_settings().max_room_duration_hours
if not bypass_approval and (duration > max_duration or member["fine_amount"] > 0):
    raise BusinessRuleError(
        f"Booking memerlukan persetujuan Pustakawan (durasi > {max_duration:g} jam atau anggota memiliki denda)."
    )
```

Pesan error sekarang **dinamis mengikuti konfigurasi** — tidak akan menyesatkan kalau suatu saat limit berubah.

### Prosedur uji

1. Edit `data/policy/aturan_ruang.md` → ubah "maksimal **2 jam**" menjadi "maksimal **3 jam**".
2. Edit `libflow-ai/.env` → `MAX_ROOM_DURATION_HOURS=3`.
3. Restart server.
4. Minta booking RM-C 09-11 (2 jam) → **harus langsung confirmed, tidak masuk HITL**.
5. Minta booking RM-C 09-12 (3 jam) → **masih langsung confirmed** (karena tepat batas).
6. Minta booking RM-C 09-13 (4 jam) → **masuk HITL** dengan pesan "durasi > 3 jam".
7. **Kembalikan ke 2** setelah uji selesai (penting agar skenario modul tetap konsisten).

### Prinsip yang dipelajari

> *"Sebuah aturan bisnis yang punya nomor hanya boleh ditulis satu kali di seluruh codebase. Semua tempat yang membutuhkannya membaca dari sumber yang sama."*

### Perintah commit

```powershell
git add libflow-ai/app/services/library_service.py
git commit -m "Latihan 3.2: fix hardcode duration, baca max_room_duration_hours dari settings"
```

---

## 3. Latihan 3.3 — Guardrail Baru: Batas Hari Pemesanan

### Tujuan

Mencegah pemustaka memesan ruang terlalu jauh di masa depan (misal 6 bulan), yang biasanya menguasai kalender tanpa alasan jelas. Batas default: **7 hari** ke depan.

### Perubahan

#### 3.3.A — `app/config.py` (tambah di kelas `Settings`)

```python
max_booking_days_ahead: int = 7
```

#### 3.3.B — `app/agent/guardrails.py` (import & signature baru)

```python
from datetime import date

from app.config import get_settings

def evaluate_booking_guardrail(
    member: dict,
    start_hour: int,
    end_hour: int,
    booking_date: str | None = None,   # ← PARAMETER BARU, opsional
) -> tuple[bool, str]:
    settings = get_settings()
    duration = end_hour - start_hour
    reasons: list[str] = []
    if duration > settings.max_room_duration_hours:
        reasons.append(
            f"Durasi booking ({duration} jam) melebihi batas otomatis "
            f"{settings.max_room_duration_hours:g} jam."
        )
    if member["fine_amount"] > settings.max_fine_auto_allow:
        reasons.append(
            f"Anggota memiliki tunggakan denda Rp{member['fine_amount']:,}."
        )
    if booking_date:
        try:
            target = date.fromisoformat(booking_date)
            delta_days = (target - date.today()).days
            if delta_days > settings.max_booking_days_ahead:
                reasons.append(
                    f"Tanggal booking ({booking_date}) berjarak {delta_days} hari dari hari ini, "
                    f"melebihi batas otomatis {settings.max_booking_days_ahead} hari."
                )
        except ValueError:
            pass  # LLM mungkin kirim tanggal non-ISO; abaikan validasi di guardrail
    if reasons:
        return (True, " ".join(reasons) + " Wajib persetujuan Pustakawan (HITL).")
    return (False, "")
```

**Keputusan desain:**
- `booking_date` dibuat **opsional** supaya tes lama (`test_booking_guardrail_flags_over_two_hours`) tetap lulus tanpa dimodifikasi — **backward compatible**.
- `try/except ValueError` membuat guardrail tetap bekerja meski LLM mengirim format tanggal eksentrik.

#### 3.3.C — `app/agent/graph.py` (hubungkan parameter baru)

```python
# Di cabang book_meeting_room
need_hitl, reason = evaluate_booking_guardrail(
    member,
    args.start_hour,
    args.end_hour,
    booking_date=args.booking_date,    # ← parameter baru
)
```

#### 3.3.D — `tests/test_latihan.py` (unit test baru)

```python
from datetime import date, timedelta
from app.agent.guardrails import evaluate_booking_guardrail
from app.config import get_settings


def _clean_member() -> dict:
    return {"nim": "2301001", "name": "Raka", "fine_amount": 0}


def test_booking_terlalu_jauh_butuh_persetujuan():
    settings = get_settings()
    far_date = (date.today() + timedelta(days=settings.max_booking_days_ahead + 3)).isoformat()
    need_hitl, reason = evaluate_booking_guardrail(
        _clean_member(),
        start_hour=9, end_hour=11,
        booking_date=far_date,
    )
    assert need_hitl is True
    assert "hari" in reason.lower()
    assert str(settings.max_booking_days_ahead) in reason


def test_booking_besok_lolos():
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    need_hitl, reason = evaluate_booking_guardrail(
        _clean_member(),
        start_hour=9, end_hour=11,
        booking_date=tomorrow,
    )
    assert need_hitl is False
    assert reason == ""
```

### Hasil `uv run pytest -v`

```
tests/test_guardrails.py::test_borrow_guardrail_flags_fine PASSED        [  8%]
tests/test_guardrails.py::test_borrow_guardrail_allows_clean_member PASSED [ 16%]
tests/test_guardrails.py::test_booking_guardrail_flags_over_two_hours PASSED [ 25%]
tests/test_guardrails.py::test_booking_guardrail_allows_two_hours_clean PASSED [ 33%]
tests/test_latihan.py::test_booking_terlalu_jauh_butuh_persetujuan PASSED [ 41%]
tests/test_latihan.py::test_booking_besok_lolos PASSED                   [ 50%]
tests/test_library_service.py::test_borrow_book_updates_stock_and_is_idempotent PASSED [ 58%]
tests/test_library_service.py::test_borrow_book_blocked_for_member_with_fine PASSED [ 66%]
tests/test_library_service.py::test_room_booking_detects_conflict_and_suggests_alternatives PASSED [ 75%]
tests/test_library_service.py::test_room_booking_idempotent_and_pdf_created PASSED [ 83%]
tests/test_library_service.py::test_fault_injection_raises_service_unavailable PASSED [ 91%]
tests/test_library_service.py::test_thread_memory_persists_in_order PASSED [100%]

============================= 12 passed in 1.26s ==============================
```

**12/12 lulus** — 10 tes lama tetap hijau, 2 tes baru hijau. Zero regresi.

### Perintah commit

```powershell
git add libflow-ai/app/config.py libflow-ai/app/agent/guardrails.py libflow-ai/app/agent/graph.py libflow-ai/tests/test_latihan.py
git commit -m "Latihan 3.3: guardrail max_booking_days_ahead + unit test"
```

---

## 4. Latihan 3.4 — Gangguan API & Idempotensi

### 4.1 Fault Injection — Retry Otomatis

Endpoint `POST /api/faults/{service_name}` dengan body `{"enabled": true}` meng-toggle fault SQL di tabel `system_faults`. Fault `catalog_api` memaksa `search_books`/`borrow_book`/`renew_loan` melempar `ServiceUnavailableError`.

**Pengujian manual via `curl`:**
```powershell
curl -X POST http://127.0.0.1:8000/api/faults/catalog_api -H "Content-Type: application/json" -d '{\"enabled\": true}'
```

Chat permintaan: *"Cari semua buku kategori AI dan ML."*

**Jejak eksekusi (dari trace Live Checklist):**
```
6 langkah · 5.5 dtk
├── Memahami tujuan permintaan pemustaka
├── Memuat memori percakapan (2 pesan) & aturan (BM25)   1.4 ms
├── Iterasi 1: memilih tool (search_books)                2505.4 ms
├── Retry search_books (percobaan 1)                      ← _run_with_retry aktif
├── MCP Tool: search_books (tanda merah)                  353.6 ms
└── Iterasi 2: menyusun jawaban akhir                    2250.1 ms
```

**Balasan agen:**
> Maaf, saat ini sistem katalog buku sedang mengalami gangguan sementara. Silakan hubungi petugas di meja informasi untuk mendapatkan bantuan lebih lanjut.
>
> _Semangat belajar hari ini..._

**Yang terbukti:**
1. `_run_with_retry` di [`graph.py:87-114`](../app/agent/graph.py) mencoba 2x (sesuai `max_attempts=2`), tercatat "Retry search_books (percobaan 1)".
2. Setelah retry habis, `ServiceUnavailableError` ditangkap `_dispatch_tool`, dikonversi ke `{"error": "SERVICE_UNAVAILABLE", "message": "...", "suggestion": "..."}`.
3. Agen **tidak crash**, merespons sopan sesuai prinsip 6 system prompt.

![Retry otomatis saat fault aktif](screenshots/latihan-3.4-fault-retry.jpg)

Matikan fault setelahnya:
```powershell
curl -X POST http://127.0.0.1:8000/api/faults/catalog_api -H "Content-Type: application/json" -d '{\"enabled\": false}'
```

### 4.2 Idempotency — `make_idempotency_key` (SHA-256)

**Kode kunci** ([`library_service.py:22-24`](../app/services/library_service.py)):
```python
def make_idempotency_key(*parts: object) -> str:
    raw = "|".join(str(p).strip().lower() for p in parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]
```

**Cara pakai di `borrow_book`:**
```python
idem = idempotency_key or make_idempotency_key(
    "loan", nim, book["book_id"], date.today().isoformat()
)
existing = conn.execute(
    "SELECT * FROM loans WHERE idempotency_key = ?", (idem,)
).fetchone()
if existing:
    res = dict(existing)
    res["idempotent_replay"] = True
    return res
```

**Komposisi key:** `("loan", nim, book_id, tanggal_hari_ini)` → di-join `|`, lowercased, lalu SHA-256 dipotong 20 karakter heksadesimal.

**Mengapa SHA-256 bukan sekadar concat?**
- Panjang tetap (20 char hex), cocok untuk kolom `UNIQUE` di SQLite.
- Tidak membocorkan data sensitif ke primary key (contoh: NIM hash tidak bisa di-reverse).
- Collision probability praktis nol untuk ruang masalah ini.

### 4.3 Bukti Idempotency — Dua Panggilan Identik

Pengujian via Python REPL:

```python
r1 = borrow_book(nim='2301001', book_id='BK-002')
# loan_id=LN-674E8F, idempotent_replay=False

r2 = borrow_book(nim='2301001', book_id='BK-002')   # IDENTIK
# loan_id=LN-674E8F, idempotent_replay=True        ← SAMA!

# Key yang dihasilkan:
make_idempotency_key('loan', '2301001', 'BK-002', date.today().isoformat())
# → '8564dbf4b4a707866afb'  (20 char SHA-256 slice)
```

**Dampak:**
- Kolom `loans.available_copies` BK-002 hanya berkurang 1 (bukan 2) walaupun user salah double-click tombol pinjam.
- Tidak ada pinjaman ganda yang perlu di-rollback manual.
- PDF bukti tidak dibuat ulang (file yang sama dipakai).

### 4.4 Analisis Tabel Metrik Observability

Dari tab Kontrol pasca-sesi:

| Metrik | Nilai yang diamati (sesi Latihan 3.1 Approve) | Arti operasional |
|---|---|---|
| **Latensi** | 33.161 ms (sekitar 33 detik) | End-to-end dari user click sampai jawaban final. Didominasi iterasi 1 LLM `24.224 ms` (DeepSeek berpikir memilih tool). |
| **Token** | 10.218 | Total prompt + completion token. System prompt + 3 policy chunks + 7 iterasi tool call = besar. |
| **Tool MCP** | 2 | `check_room_availability` + `book_meeting_room`. Konsisten dengan prinsip 2 ("JANGAN mengarang data"). |
| **Retry** | 0 | Backend sehat (fault off). Pada sesi 3.4 nilai ini naik sesuai `_run_with_retry`. |

**Rekomendasi produksi:**
- Jika p95 Latensi > 20 detik → ganti model ke varian yang lebih cepat (`deepseek-chat-lite` atau kompresi prompt).
- Jika Token > 15k per interaksi → prune policy context (kurangi `top_k` BM25 atau singkat chunk).
- Jika Retry > 3 dalam 5 menit → buka incident di sistem monitoring, mungkin ada gangguan infrastruktur.
- Metrik ini bisa dikirim ke Langfuse (sudah disiapkan `LANGFUSE_ENABLED` di `.env`) untuk dasbor time-series.

---

## 5. Ringkasan Perubahan Kode Praktikum 3

| File | Perubahan | Latihan |
|---|---|---|
| [`app/services/library_service.py`](../app/services/library_service.py) | Import `get_settings` • Pakai `max_room_duration_hours` di `book_room` | 3.2 |
| [`app/config.py`](../app/config.py) | Tambah `max_booking_days_ahead: int = 7` | 3.3 |
| [`app/agent/guardrails.py`](../app/agent/guardrails.py) | Import `date` • Signature `evaluate_booking_guardrail(..., booking_date=None)` + validasi delta hari | 3.3 |
| [`app/agent/graph.py`](../app/agent/graph.py) | Hubungkan `args.booking_date` ke guardrail | 3.3 |
| [`tests/test_latihan.py`](../tests/test_latihan.py) | 2 unit test baru | 3.3 |

## 6. Checklist Pengumpulan Praktikum 3

- [x] Latihan 3.1: dokumentasi alur HITL + `AP-D158B6` approved + analisis `bypass_approval=True`.
- [ ] Latihan 3.2: perbaikan kode diterapkan; prosedur uji manual (ubah `.env` + policy → verifikasi → kembalikan) perlu dijalankan sendiri.
- [x] Latihan 3.3: setting + guardrail + unit test (2 test baru) + `12/12 pytest` hijau.
- [x] Latihan 3.4: fault injection (`Retry search_books percobaan 1`) + bukti idempotency `LN-674E8F` dengan `idempotent_replay=True` + analisis metrik Observability.
- [ ] Commit per latihan (3.2, 3.3) **tanpa `.env`**.

## 7. Perintah Commit Praktikum 3

```powershell
cd "D:\Semester 5\agentic ai\Agentic-AI"

git add libflow-ai/app/services/library_service.py
git commit -m "Latihan 3.2: fix hardcode duration di book_room, baca dari settings"

git add libflow-ai/app/config.py libflow-ai/app/agent/guardrails.py libflow-ai/app/agent/graph.py libflow-ai/tests/test_latihan.py
git commit -m "Latihan 3.3: guardrail max_booking_days_ahead + 2 unit test"

git add libflow-ai/docs/LAPORAN_PRAKTIKUM_3.md libflow-ai/docs/screenshots/latihan-3.1-*.jpg libflow-ai/docs/screenshots/latihan-3.4-*.jpg
git commit -m "docs(praktikum-3): laporan HITL, guardrail baru, fault & idempotency"
```
