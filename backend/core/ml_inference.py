
import io
from collections import Counter
from functools import lru_cache
from pathlib import Path

import torch
import torch.nn as nn
from PIL import Image
from torchvision import transforms
from transformers import Dinov2Model
from ultralytics import YOLO


# =========================================================
# 1. KONFIGURASI
# =========================================================

MODEL_DIR = (
    Path(__file__).resolve().parent.parent.parent
    / "ml_models"
)

YOLO_CHECKPOINT = MODEL_DIR / "yolo_cardd_best.pt"

PART_CHECKPOINT = (
    MODEL_DIR / "diagnocar_cv_DINOv2_seed42_jenis_kerusakan.pt"
)

SEVERITY_CHECKPOINT = (
    MODEL_DIR / "diagnocar_cv_DINOv2_seed42_severity.pt"
)

BACKBONE_NAME = "facebook/dinov2-base"

DEVICE = torch.device("cuda" if torch.cuda.is_available() else "cpu")
YOLO_DEVICE = 0 if DEVICE.type == "cuda" else "cpu"

# Pengaturan deteksi YOLO
DET_CONF = 0.25
DET_IOU = 0.50
AGNOSTIC_NMS = True
IMGSZ = 640

# Pengaturan crop untuk klasifikasi bagian
CROP_MARGIN = 0.15
MIN_CROP_FRAC = 0.25
PART_MIN_CONF = 0.40

# Tidak menggunakan YOLO tambahan untuk deteksi mobil.
# Severity menggunakan foto keseluruhan.
SEV_ON_CAR_CROP = False

PART_CLASSES = [
    "bumper_dent",
    "bumper_scratch",
    "door_dent",
    "door_scratch",
    "glass_shatter",
    "head_lamp",
    "tail_lamp",
    "unknown",
]

SEVERITY_CLASSES = [
    "01-minor",
    "02-moderate",
    "03-severe",
]

SEV_LEVELS = ["minor", "moderate", "severe"]

SEV_ID = {
    "minor": "ringan",
    "moderate": "sedang",
    "severe": "berat",
}

LABEL_ID = {
    "dent": "penyok",
    "scratch": "goresan",
    "crack": "retak",
    "shattered_glass": "kaca pecah",
    "broken_lamp": "lampu rusak",
    "flat_tire": "ban kempis",
}

PART_OF_CLASS = {
    "bumper_dent": "bumper",
    "bumper_scratch": "bumper",
    "door_dent": "door",
    "door_scratch": "door",
    "glass_shatter": "glass",
    "head_lamp": "head_lamp",
    "tail_lamp": "tail_lamp",
    "unknown": "unknown",
}

PART_ID = {
    "bumper": "bemper",
    "door": "pintu",
    "glass": "kaca",
    "head_lamp": "lampu depan",
    "tail_lamp": "lampu belakang",
    "tire": "ban",
}

FIXED_PART = {
    "shattered_glass": "glass",
    "flat_tire": "tire",
}

PARTS_BY_LABEL = {
    "broken_lamp": ["head_lamp", "tail_lamp"],
    "crack": ["glass"],
}

PARTS_DEFAULT = [
    "bumper",
    "door",
]

IMAGE_TRANSFORM = transforms.Compose([
    transforms.Resize((224, 224)),
    transforms.ToTensor(),
    transforms.Normalize(
        mean=(0.485, 0.456, 0.406),
        std=(0.229, 0.224, 0.225),
    ),
])


# =========================================================
# 2. ARSITEKTUR DINOv2
# =========================================================

class DINOv2Classifier(nn.Module):

    def __init__(self, num_classes):
        super().__init__()

        self.backbone = Dinov2Model.from_pretrained(
            BACKBONE_NAME
        )

        self.head = nn.Sequential(
            nn.Linear(1536, 128),
            nn.ReLU(),
            nn.BatchNorm1d(128),
            nn.Dropout(0.5),
            nn.Linear(128, num_classes),
        )

    def forward(self, pixel_values):

        outputs = self.backbone(
            pixel_values=pixel_values
        )

        features = outputs.last_hidden_state

        cls_token = features[:, 0, :]
        patch_tokens = features[:, 1:, :]

        mean_patch = patch_tokens.mean(dim=1)

        combined_features = torch.cat(
            [cls_token, mean_patch],
            dim=1,
        )

        return self.head(combined_features)


# =========================================================
# 3. UTILITAS GAMBAR
# =========================================================

def to_pil(image):

    if isinstance(image, Image.Image):
        return image.convert("RGB")

    if isinstance(image, (bytes, bytearray)):
        return Image.open(
            io.BytesIO(image)
        ).convert("RGB")

    return Image.open(image).convert("RGB")


def expand_box(box, margin, width, height):

    x1, y1, x2, y2 = box

    margin_x = (x2 - x1) * margin
    margin_y = (y2 - y1) * margin

    return [
        max(0, int(x1 - margin_x)),
        max(0, int(y1 - margin_y)),
        min(width, int(x2 + margin_x)),
        min(height, int(y2 + margin_y)),
    ]


def fit_interval(a, b, limit):

    if a < 0:
        b -= a
        a = 0

    if b > limit:
        a -= b - limit
        b = limit

    return max(0, a), min(limit, b)


def crop_with_margin(
    image,
    box,
    margin=CROP_MARGIN,
    min_side=0,
):

    width, height = image.size

    x1, y1, x2, y2 = box

    margin_x = (x2 - x1) * margin
    margin_y = (y2 - y1) * margin

    x1 -= margin_x
    x2 += margin_x
    y1 -= margin_y
    y2 += margin_y

    if min_side:

        if x2 - x1 < min_side:
            center_x = (x1 + x2) / 2
            x1 = center_x - min_side / 2
            x2 = center_x + min_side / 2

        if y2 - y1 < min_side:
            center_y = (y1 + y2) / 2
            y1 = center_y - min_side / 2
            y2 = center_y + min_side / 2

    x1, x2 = fit_interval(x1, x2, width)
    y1, y2 = fit_interval(y1, y2, height)

    return image.crop((
        int(x1),
        int(y1),
        int(x2),
        int(y2),
    ))


# =========================================================
# 4. KLASIFIKASI BAGIAN KENDARAAN
# =========================================================

def pick_part(probabilities, label):

    if label in FIXED_PART:
        return FIXED_PART[label], None

    mass = {}

    for class_name, probability in zip(
        PART_CLASSES,
        probabilities,
    ):

        part = PART_OF_CLASS[class_name]

        mass[part] = (
            mass.get(part, 0.0) + float(probability)
        )

    candidates = PARTS_BY_LABEL.get(
        label,
        PARTS_DEFAULT,
    )

    best_part = max(
        candidates,
        key=lambda part: mass.get(part, 0.0),
    )

    confidence = mass.get(best_part, 0.0)

    if confidence < PART_MIN_CONF:
        return None, None

    return best_part, round(confidence, 4)


# =========================================================
# 5. DESKRIPSI HASIL
# =========================================================

def build_description(detections, severity):

    if not detections:
        return (
            "Tidak ada kerusakan terdeteksi. "
            "Coba foto lebih dekat atau dengan pencahayaan lebih baik."
        )

    descriptions = []

    for detection in detections:

        label = detection["label_id"]
        part = detection.get("part_id")

        if detection["label"] in FIXED_PART or not part:
            descriptions.append(label)

        elif detection["label"] == "broken_lamp":
            descriptions.append(f"{part} rusak")

        else:
            descriptions.append(f"{label} di {part}")

    counts = Counter(descriptions)

    damage_summary = ", ".join(
        f"{count} {name}"
        for name, count in counts.items()
    )

    text = (
        f"Terdeteksi {len(detections)} kerusakan: "
        f"{damage_summary}."
    )

    if severity:

        text += (
            f" Tingkat keparahan keseluruhan: "
            f"{severity['level_id']} "
            f"({severity['confidence']:.0%})"
        )

        if severity["confidence"] < 0.5:
            text += " (perkiraan kasar)."
        else:
            text += "."

    return text


# =========================================================
# 6. ENGINE DIAGNOCAR
# =========================================================

class DiagnoCar:

    def __init__(self):

        self.device = DEVICE

        # Periksa checkpoint
        for checkpoint in [
            YOLO_CHECKPOINT,
            PART_CHECKPOINT,
            SEVERITY_CHECKPOINT,
        ]:

            if not checkpoint.exists():
                raise FileNotFoundError(
                    f"Checkpoint tidak ditemukan: {checkpoint}"
                )

        # Memuat YOLO CARDD
        print("[DiagnoCar] Memuat YOLO CARDD...")

        self.detector = YOLO(str(YOLO_CHECKPOINT))

        # Memuat DINOv2 bagian kendaraan
        print("[DiagnoCar] Memuat DINOv2 Part...")

        self.part_net, self.part_tf = self.load_classifier(
            PART_CHECKPOINT,
            len(PART_CLASSES),
        )

        # Memuat DINOv2 severity
        print("[DiagnoCar] Memuat DINOv2 Severity...")

        self.severity_net, self.severity_tf = (
            self.load_classifier(
                SEVERITY_CHECKPOINT,
                len(SEVERITY_CLASSES),
            )
        )

        print("[DiagnoCar] Semua model berhasil dimuat.")

    def load_classifier(self, checkpoint, num_classes):

        model = DINOv2Classifier(num_classes)

        state_dict = torch.load(
            checkpoint,
            map_location=self.device,
            weights_only=True,
        )

        model.load_state_dict(state_dict)

        model.to(self.device)
        model.eval()

        return model, IMAGE_TRANSFORM

    @torch.inference_mode()
    def predict_probabilities(self, model, transform, images):

        tensors = torch.stack([
            transform(image)
            for image in images
        ]).to(self.device)

        logits = model(tensors)

        probabilities = torch.softmax(
            logits,
            dim=1,
        )

        return probabilities.cpu().tolist()

    # -----------------------------------------------------
    # ANALISIS GAMBAR
    # -----------------------------------------------------

    def analyze(
        self,
        image,
        det_conf=DET_CONF,
        det_iou=DET_IOU,
    ):

        image = to_pil(image)

        width, height = image.size

        # Saat ini tidak ada crop mobil tambahan.
        work = image
        offset_x, offset_y = 0, 0

        # 1. YOLO: deteksi lokasi dan jenis kerusakan
        result = self.detector.predict(
            source=work,
            imgsz=IMGSZ,
            conf=det_conf,
            iou=det_iou,
            agnostic_nms=AGNOSTIC_NMS,
            device=YOLO_DEVICE,
            verbose=False,
        )[0]

        pairs = []

        for box in result.boxes:

            coordinates = box.xyxy[0].tolist()

            label = result.names[int(box.cls.item())]

            detection = {
                "label": label,
                "label_id": LABEL_ID.get(label, label),
                "confidence": round(
                    float(box.conf.item()),
                    4,
                ),
                "bbox": [
                    max(0, round(coordinates[0] + offset_x)),
                    max(0, round(coordinates[1] + offset_y)),
                    min(width, round(coordinates[2] + offset_x)),
                    min(height, round(coordinates[3] + offset_y)),
                ],
                "part": None,
                "part_id": None,
                "part_confidence": None,
            }

            pairs.append((detection, coordinates))

        pairs.sort(
            key=lambda item: item[0]["confidence"],
            reverse=True,
        )

        detections = [
            detection
            for detection, _ in pairs
        ]

        # 2. DINOv2 Part: klasifikasi bagian kendaraan
        indices = [
            index
            for index, detection in enumerate(detections)
            if detection["label"] not in FIXED_PART
        ]

        for detection in detections:

            if detection["label"] in FIXED_PART:

                detection["part"], _ = pick_part(
                    None,
                    detection["label"],
                )

        if indices:

            min_side = (
                MIN_CROP_FRAC * min(width, height)
            )

            crops = [
                crop_with_margin(
                    work,
                    pairs[index][1],
                    CROP_MARGIN,
                    min_side,
                )
                for index in indices
            ]

            part_probabilities = self.predict_probabilities(
                self.part_net,
                self.part_tf,
                crops,
            )

            for index, probabilities in zip(
                indices,
                part_probabilities,
            ):

                (
                    detections[index]["part"],
                    detections[index]["part_confidence"],
                ) = pick_part(
                    probabilities,
                    detections[index]["label"],
                )

        for detection in detections:

            detection["part_id"] = PART_ID.get(
                detection["part"]
            )

        # 3. DINOv2 Severity: tingkat keparahan keseluruhan
        severity = None

        if detections:

            severity_probabilities = (
                self.predict_probabilities(
                    self.severity_net,
                    self.severity_tf,
                    [work],
                )[0]
            )

            best_index = max(
                range(len(severity_probabilities)),
                key=severity_probabilities.__getitem__,
            )

            level = SEV_LEVELS[best_index]

            severity = {
                "level": level,
                "level_id": SEV_ID[level],
                "confidence": round(
                    severity_probabilities[best_index],
                    4,
                ),
                "probabilities": {
                    level_name: round(probability, 4)
                    for level_name, probability in zip(
                        SEV_LEVELS,
                        severity_probabilities,
                    )
                },
            }

        return {
            "image_size": {
                "width": width,
                "height": height,
            },
            "car_box": None,
            "detections": detections,
            "severity": severity,
            "description": build_description(
                detections,
                severity,
            ),
        }


# =========================================================
# 7. CACHE ENGINE
# =========================================================

@lru_cache(maxsize=1)
def get_engine():

    return DiagnoCar()


# =========================================================
# 8. FUNGSI YANG DIPANGGIL OLEH VIEWS.PY
# =========================================================

def predict_image(image):

    engine = get_engine()

    return engine.analyze(image)
