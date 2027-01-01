"""CPU benchmark adapters around scikit-learn and the installed Anomalib models."""

import io
from pathlib import Path

import numpy as np
from PIL import Image


def rgb_pixels(encoded: bytes, size: int, mode: str, width: int, height: int) -> np.ndarray:
    """Enforce the qualified native metadata before resampling to RGB."""
    with Image.open(io.BytesIO(encoded)) as image:
        if image.format != "PNG" or image.mode != mode or image.size != (width, height):
            raise ValueError("Decoded image does not match the Gold metadata")
        return np.array(image.convert("RGB").resize((size, size), Image.Resampling.BILINEAR))


def descriptors(pixels: np.ndarray, settings: dict) -> np.ndarray:
    from skimage.feature import hog

    image = Image.fromarray(pixels)
    gray = np.asarray(image.convert("L"), dtype=np.float32) / 255
    cell = settings["hog_pixels_per_cell"]
    gradients = hog(gray, orientations=9, pixels_per_cell=(cell, cell), cells_per_block=(2, 2), block_norm="L2-Hys")
    hist = [np.histogram(channel, bins=settings["histogram_bins"], range=(0, 256))[0]
            for channel in pixels.transpose(2, 0, 1)]
    return np.concatenate([gradients, np.concatenate(hist) / gray.size])


class Baseline:
    """A standardized colour histogram and HOG descriptor scored with mean k-NN distance."""

    def __init__(self, settings: dict) -> None:
        self.settings = settings

    def fit(self, images: list[np.ndarray]) -> None:
        from sklearn.neighbors import NearestNeighbors
        from sklearn.preprocessing import StandardScaler

        vectors = np.stack([descriptors(image, self.settings) for image in images])
        self.scaler = StandardScaler().fit(vectors)
        self.knn = NearestNeighbors(n_neighbors=self.settings["neighbors"], algorithm="brute", n_jobs=1)
        self.knn.fit(self.scaler.transform(vectors))

    def score(self, image: np.ndarray) -> float:
        vector = self.scaler.transform(descriptors(image, self.settings)[None])
        distances, _ = self.knn.kneighbors(vector)
        return float(distances.mean())

    def save(self, path: Path) -> None:
        import joblib

        joblib.dump((self.scaler, self.knn), path, compress=3)

    def load(self, path: Path) -> None:
        import joblib

        self.scaler, self.knn = joblib.load(path)


def image_tensor(image: np.ndarray):
    import torch

    pixels = torch.from_numpy(image).permute(2, 0, 1).float().div_(255)
    mean = torch.tensor([0.485, 0.456, 0.406])[:, None, None]
    std = torch.tensor([0.229, 0.224, 0.225])[:, None, None]
    return pixels.sub_(mean).div_(std)


class DeepCandidate:
    """Fit the Anomalib candidate without a datamodule or post-processor."""

    def __init__(self, name: str, settings: dict, workspace: Path) -> None:
        from anomalib.models import Padim, Patchcore

        self.workspace = workspace
        common = {"backbone": settings["backbone"], "layers": settings["layers"], "pre_trained": False,
                  "pre_processor": False, "post_processor": False, "evaluator": False, "visualizer": False}
        if name == "patchcore":
            self.module = Patchcore(
                **common, coreset_sampling_ratio=settings["coreset_sampling_ratio"],
                num_neighbors=settings["neighbors"],
            )
        elif name == "padim":
            self.module = Padim(**common, n_features=settings["n_features"])
        else:
            raise ValueError(f"Unknown Anomalib candidate {name}")

    def fit(self, images: list[np.ndarray], weights: Path, batch_size: int) -> None:
        import torch
        from anomalib.callbacks import ModelCheckpoint
        from anomalib.data import ImageBatch
        from anomalib.engine import Engine
        from torch.utils.data import DataLoader

        backbone = self.module.model.feature_extractor.feature_extractor
        state = torch.load(weights, map_location="cpu", weights_only=True)
        # Ignore the classifier and let BatchNorm supply its legacy tracking buffers.
        backbone.load_state_dict({name: state[name] for name in backbone.state_dict() if name in state}, strict=True)
        loader = DataLoader(
            [image_tensor(image) for image in images], batch_size=batch_size, shuffle=False, num_workers=0,
            collate_fn=lambda rows: ImageBatch(image=torch.stack(rows)),
        )
        engine = Engine(
            accelerator="cpu", devices=1, deterministic=True, limit_val_batches=0, num_sanity_val_steps=0,
            callbacks=[ModelCheckpoint(save_top_k=0, save_last=False)],
            logger=False, enable_progress_bar=False, enable_model_summary=False,
            default_root_dir=self.workspace,
        )
        engine.fit(model=self.module, train_dataloaders=loader)
        self.module.eval()

    def predict(self, image: np.ndarray):
        import torch

        with torch.inference_mode():
            return self.module.model(image_tensor(image).unsqueeze(0))

    def score(self, image: np.ndarray) -> float:
        return float(self.predict(image).pred_score.reshape(-1)[0])

    def save(self, path: Path) -> None:
        import torch

        torch.save(self.module.state_dict(), path)

    def load(self, path: Path) -> None:
        import torch

        self.module.load_state_dict(torch.load(path, map_location="cpu", weights_only=True), strict=True)
        self.module.eval()
