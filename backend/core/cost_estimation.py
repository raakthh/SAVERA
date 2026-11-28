
from collections import defaultdict
from decimal import Decimal
from statistics import median

from .models import RepairCost, AIPhotoAssessment


# =========================================================
# 1. PEMETAAN LABEL AI KE REFERENSI REPAIR COST
# =========================================================

DAMAGE_TYPE_MAP = {
    "dent": "Dent",
    "scratch": "Scratch",
    "crack": "Crack",
    "shattered_glass": "Shatter",
    "broken_lamp": "Broken",
}

PART_MAP = {
    "door": "Door",
    "head_lamp": "Headlamp Assembly",
}

SEVERITY_MAP = {
    "minor": "Minor",
    "moderate": "Moderate",
    "severe": "Severe",
}

SEVERITY_ORDER = {
    "Minor": 1,
    "Moderate": 2,
    "Severe": 3,
}

REPAIR_ACTIONS = [
    "Repair",
    "Replace",
    "Repaint",
]


# =========================================================
# 2. UTILITAS
# =========================================================

def money_value(value):
    """
    Mengubah Decimal menjadi angka yang aman untuk JSON.
    """

    if value is None:
        return None

    value = Decimal(value)

    if value == value.to_integral_value():
        return int(value)

    return float(value)


def normalize(value):
    if value is None:
        return ""

    return str(value).strip().lower()


def get_latest_assessments(service_request):
    """
    Mengambil satu assessment terbaru untuk setiap foto.
    Riwayat assessment lama tidak ikut dihitung.
    """

    latest = []

    photos = service_request.photos.all().order_by("photo_id")

    for photo in photos:
        assessment = (
            AIPhotoAssessment.objects
            .filter(photo=photo)
            .order_by("-created_at", "-assessment_id")
            .first()
        )

        if assessment:
            latest.append(assessment)

    return latest


# =========================================================
# 3. NORMALISASI HASIL DETEKSI
# =========================================================

def normalize_detection(
    detection,
    assessment,
    severity_override=None,
):
    """
    Mengubah satu hasil deteksi AI menjadi format internal.
    """

    label = normalize(detection.get("label"))
    part = normalize(detection.get("part"))
    part_id = detection.get("part_id")

    damage_type = DAMAGE_TYPE_MAP.get(label)
    vehicle_part = PART_MAP.get(part)

    if severity_override:
        severity = SEVERITY_MAP.get(
            normalize(severity_override)
        )
    else:
        severity_data = assessment.severity or {}

        severity_level = normalize(
            severity_data.get("level")
        )

        severity = SEVERITY_MAP.get(severity_level)

    unresolved_reasons = []

    if not damage_type:
        unresolved_reasons.append(
            "Jenis kerusakan belum memiliki pemetaan referensi."
        )

    if not vehicle_part:
        part_id_normalized = str(part_id or "").strip().lower()

        if part == "bumper" or part_id_normalized == "bemper":
            unresolved_reasons.append(
                "Bemper terdeteksi, tetapi posisinya belum diketahui "
                "(depan atau belakang). Mekanik perlu memverifikasi."
            )

        elif part == "tail_lamp" or part_id_normalized == "lampu belakang":
            unresolved_reasons.append(
                "Lampu belakang berhasil diidentifikasi, tetapi "
                "referensi harga Rear Lamp Assembly belum tersedia."
            )

        elif part == "glass":
            unresolved_reasons.append(
                "Kaca terdeteksi, tetapi jenisnya belum dapat dipastikan "
                "sebagai windshield."
            )

        elif part in ("", "none", "unknown"):
            unresolved_reasons.append(
                "Part kendaraan belum berhasil diidentifikasi oleh AI. "
                "Mekanik perlu menentukan lokasi kerusakan."
            )

        else:
            unresolved_reasons.append(
                "Part kendaraan belum memiliki pemetaan referensi biaya."
            )

    if not severity:
        unresolved_reasons.append(
            "Severity AI tidak tersedia atau tidak dikenali."
        )

    return {
        "label": label,
        "part": part or None,
        "part_id": part_id,
        "vehicle_part": vehicle_part,
        "damage_type": damage_type,
        "damage_type": damage_type,
        "severity": severity,
        "confidence": detection.get("confidence"),
        "part_confidence": detection.get("part_confidence"),
        "photo_id": assessment.photo_id,
        "filename": assessment.photo.original_filename,
        "assessment_id": assessment.assessment_id,
        "unresolved_reasons": unresolved_reasons,
    }


# =========================================================
# 4. PENGELOMPOKAN DAN DEDUPLIKASI
# =========================================================

def group_detections(
    assessments,
    severity_override=None,
):
    """
    Mengelompokkan kerusakan berdasarkan part dan damage type.

    Jika kerusakan yang sama terlihat pada beberapa foto,
    jumlah yang digunakan adalah jumlah deteksi terbanyak
    dalam satu foto, bukan penjumlahan semua foto.

    Severity tertinggi dipilih jika hasil antarfoto berbeda.
    """

    grouped = defaultdict(list)
    unresolved = []

    for assessment in assessments:
        detections = assessment.detections or []

        if not isinstance(detections, list):
            continue

        for detection in detections:
            if not isinstance(detection, dict):
                continue

            item = normalize_detection(
                detection,
                assessment,
                severity_override=severity_override,
            )

            if item["unresolved_reasons"]:
                unresolved.append(item)
                continue

            key = (
                item["vehicle_part"],
                item["damage_type"],
            )

            grouped[key].append(item)

    results = []

    for (vehicle_part, damage_type), items in grouped.items():

        # Hitung jumlah deteksi pada setiap foto.
        count_per_photo = defaultdict(int)

        for item in items:
            count_per_photo[item["photo_id"]] += 1

        # Jumlah maksimum dalam satu foto.
        damage_count = max(count_per_photo.values())

        # Pilih severity tertinggi sebagai pendekatan konservatif.
        severity = max(
            [item["severity"] for item in items],
            key=lambda value: SEVERITY_ORDER[value],
        )

        severity_values = sorted({
            item["severity"] for item in items
        }, key=lambda value: SEVERITY_ORDER[value])

        results.append({
            "vehicle_part": vehicle_part,
            "damage_type": damage_type,
            "severity": severity,
            "quantity": damage_count,
            "source_photos": sorted({
                item["photo_id"] for item in items
            }),
            "source_filenames": sorted({
                item["filename"] for item in items
            }),
            "severity_observed": severity_values,
            "severity_inconsistent": len(severity_values) > 1,
            "deduplication_method": (
                "Maximum detection count from one photo"
            ),
        })

    return results, unresolved


# =========================================================
# 5. PENCARIAN REFERENSI HARGA
# =========================================================

def calculate_action_estimates(
    brand,
    model,
    year,
    vehicle_part,
    damage_type,
    severity,
    quantity,
):
    """
    Mencari referensi dengan kecocokan persis.

    Estimasi total menggunakan median estimated_total_cost.
    Rentang harga menggunakan cost_min dan cost_max.
    Breakdown diambil dari baris yang totalnya paling dekat
    dengan median.
    """

    references = RepairCost.objects.filter(
        brand__iexact=brand,
        model__iexact=model,
        year=year,
        vehicle_part__iexact=vehicle_part,
        damage_type__iexact=damage_type,
        severity__iexact=severity,
        repair_action__in=REPAIR_ACTIONS,
    )

    estimates = []
    available_actions = []

    for action in REPAIR_ACTIONS:

        rows = list(
            references.filter(
                repair_action__iexact=action
            )
        )

        if not rows:
            continue

        available_actions.append(action)

        totals = [
            Decimal(row.estimated_total_cost)
            for row in rows
            if row.estimated_total_cost is not None
        ]

        if not totals:
            continue

        median_total = Decimal(str(median(totals)))

        valid_min = [
            Decimal(row.cost_min)
            for row in rows
            if row.cost_min is not None
        ]

        valid_max = [
            Decimal(row.cost_max)
            for row in rows
            if row.cost_max is not None
        ]

        # Ambil satu baris yang paling dekat dengan median.
        representative = min(
            rows,
            key=lambda row: abs(
                Decimal(row.estimated_total_cost) - median_total
            ),
        )

        estimates.append({
            "repair_action": action,
            "reference_count": len(rows),

            "estimated_total_cost": money_value(
                median_total * quantity
            ),

            "cost_min": (
                money_value(min(valid_min) * quantity)
                if valid_min else None
            ),

            "cost_max": (
                money_value(max(valid_max) * quantity)
                if valid_max else None
            ),

            "breakdown": {
                "spare_part_cost": money_value(
                    Decimal(representative.spare_part_cost) * quantity
                ),
                "labor_cost": money_value(
                    Decimal(representative.labor_cost) * quantity
                ),
                "painting_cost": money_value(
                    Decimal(representative.painting_cost) * quantity
                ),
                "additional_cost": money_value(
                    Decimal(representative.additional_cost) * quantity
                ),
            },

            "reference_data_label": representative.data_label,
            "reference_year": representative.year,
            "calculation_method": (
                "Median of matching reference estimated_total_cost"
            ),
        })

    unavailable_actions = [
        action for action in REPAIR_ACTIONS
        if action not in available_actions
    ]

    return estimates, unavailable_actions


# =========================================================
# 6. KALKULATOR UTAMA
# =========================================================

def calculate_service_request_cost(
    service_request,
    severity_override=None,
):
    """
    Menghasilkan estimasi biaya berdasarkan:
    - Data kendaraan service request.
    - Assessment AI terbaru dari setiap foto.
    - Referensi harga RepairCost.
    """

    brand = service_request.brand
    model = service_request.model
    year = service_request.year

    assessments = get_latest_assessments(service_request)

    grouped_damages, unresolved = group_detections(
    assessments,
    severity_override=severity_override,
    )

    estimated_damages = []

    for damage in grouped_damages:

        estimates, unavailable_actions = (
            calculate_action_estimates(
                brand=brand,
                model=model,
                year=year,
                vehicle_part=damage["vehicle_part"],
                damage_type=damage["damage_type"],
                severity=damage["severity"],
                quantity=damage["quantity"],
            )
        )

        if not estimates:
            damage_status = "unmatched"
        else:
            damage_status = "matched"

        estimated_damages.append({
            **damage,
            "status": damage_status,
            "available_estimates": estimates,
            "unavailable_actions": unavailable_actions,
        })

    matched_count = sum(
        1 for item in estimated_damages
        if item["status"] == "matched"
    )

    unmatched_count = sum(
        1 for item in estimated_damages
        if item["status"] == "unmatched"
    )

    if not estimated_damages and not unresolved:
        overall_status = "needs_validation"
        message = (
            "Belum terdapat deteksi kerusakan AI "
            "yang dapat digunakan untuk estimasi."
        )

    elif unresolved and matched_count:
        overall_status = "partial"
        message = (
            "Sebagian kerusakan berhasil dicocokkan, "
            "tetapi terdapat hasil yang perlu divalidasi."
        )

    elif unresolved or unmatched_count:
        overall_status = (
            "unmatched" if not matched_count else "partial"
        )
        message = (
            "Terdapat kerusakan yang belum memiliki "
            "referensi biaya yang sesuai."
        )

    else:
        overall_status = "matched"
        message = (
            "Referensi biaya ditemukan. "
            "Tindakan perbaikan tetap perlu divalidasi mekanik."
        )

    return {
        "service_request_id": service_request.service_request_id,

        "vehicle": {
            "brand": brand,
            "model": model,
            "year": year,
        },

        "status": overall_status,
        "message": message,

        "assessment_summary": {
            "total_assessments": len(assessments),
            "total_detected_damage_groups": len(grouped_damages),
            "matched_damage_groups": matched_count,
            "unmatched_damage_groups": unmatched_count,
            "unresolved_detections": len(unresolved),
        },

        "damages": estimated_damages,

        "unresolved_detections": unresolved,

        "pricing_disclaimer": (
            "Harga berasal dari DEMO / SYNTHETIC DATA "
            "dan bukan penawaran harga aktual bengkel. "
            "Estimasi wajib divalidasi oleh mekanik."
        ),

        "calculation_notes": [
            "Hanya assessment terbaru setiap foto yang digunakan.",
            "Tahun kendaraan harus cocok persis dengan referensi.",
            "Deteksi dari beberapa foto tidak langsung dijumlahkan.",
            *(
                [
                    (
                        "Severity menggunakan hasil verifikasi mekanik: "
                        f"{severity_override}."
                    )
                ]
                if severity_override
                else [
                    "Severity tertinggi dipakai jika hasil antarfoto berbeda."
                ]
            ),
            "Setiap tindakan perbaikan dihitung secara terpisah.",
            "Harga yang tidak memiliki referensi tidak dianggap nol.",
        ],

    }
