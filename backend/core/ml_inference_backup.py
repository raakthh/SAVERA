
from functools import lru_cache
from pathlib import Path

import torch
import torch.nn as nn
from PIL import Image
from torchvision import transforms
from transformers import Dinov2Model


# =========================================================
# 1. KONFIGURASI MODEL
# =========================================================

MODEL_DIR = (
    Path(__file__).resolve().parent.parent.parent
    / "ml_models"
)

DAMAGE_CHECKPOINT = (
    MODEL_DIR / "diagnocar_cv_DINOv2_seed42_jenis_kerusakan.pt"
)

SEVERITY_CHECKPOINT = (
    MODEL_DIR / "diagnocar_cv_DINOv2_seed42_severity.pt"
)

BACKBONE_NAME = "facebook/dinov2-base"

DAMAGE_CLASSES = [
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


# =========================================================
# 2. PREPROCESSING GAMBAR
# =========================================================

IMAGE_TRANSFORM = transforms.Compose([
    transforms.Resize((224, 224)),
    transforms.ToTensor(),
    transforms.Normalize(
        mean=(0.485, 0.456, 0.406),
        std=(0.229, 0.224, 0.225),
    ),
])


# =========================================================
# 3. ARSITEKTUR MODEL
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
# 4. MEMUAT CHECKPOINT
# =========================================================

def load_model(checkpoint_path, num_classes):

    if not checkpoint_path.exists():
        raise FileNotFoundError(
            f"Checkpoint tidak ditemukan: {checkpoint_path}"
        )

    model = DINOv2Classifier(num_classes)

    state_dict = torch.load(
        checkpoint_path,
        map_location="cpu",
        weights_only=True,
    )

    model.load_state_dict(state_dict)

    model.eval()

    return model


# =========================================================
# 5. MODEL CACHE
# =========================================================

@lru_cache(maxsize=1)
def get_models():

    damage_model = load_model(
        DAMAGE_CHECKPOINT,
        len(DAMAGE_CLASSES),
    )

    severity_model = load_model(
        SEVERITY_CHECKPOINT,
        len(SEVERITY_CLASSES),
    )

    return damage_model, severity_model


# =========================================================
# 6. PREPROCESSING INPUT
# =========================================================

def preprocess_image(image):

    image = image.convert("RGB")

    tensor = IMAGE_TRANSFORM(image)

    return tensor.unsqueeze(0)


# =========================================================
# 7. PREDIKSI
# =========================================================

def predict_image(image):

    damage_model, severity_model = get_models()

    input_tensor = preprocess_image(image)

    with torch.inference_mode():

        damage_logits = damage_model(input_tensor)
        severity_logits = severity_model(input_tensor)

        damage_probabilities = torch.softmax(
            damage_logits,
            dim=1,
        )[0]

        severity_probabilities = torch.softmax(
            severity_logits,
            dim=1,
        )[0]

    damage_index = int(
        torch.argmax(damage_probabilities).item()
    )

    severity_index = int(
        torch.argmax(severity_probabilities).item()
    )

    return {
        "damage": {
            "class": DAMAGE_CLASSES[damage_index],
            "confidence": round(
                float(damage_probabilities[damage_index]) * 100,
                2,
            ),
        },
        "severity": {
            "class": SEVERITY_CLASSES[severity_index],
            "confidence": round(
                float(severity_probabilities[severity_index]) * 100,
                2,
            ),
        },
    }
