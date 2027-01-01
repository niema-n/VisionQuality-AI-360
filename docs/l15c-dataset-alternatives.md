# L15C alternative detection datasets (fasteners)

## ARG_FIXINGS_3 v4 is suspended

No further review, pre-annotation or training work is done on it. Nothing is deleted: the immutable archive, `datasets/arg_fixings_3_v4_yolo26/`, the review candidate and queues, the Grounding DINO pilot files, and CVAT projects 5 and 7 stay in place and running. Its legal HOLD (Roboflow source rights, Ultralytics licence) and scientific NO-GO are unchanged.

## Method and limits

Searched GitHub, Kaggle, Mendeley/Zenodo-type repositories and Roboflow Universe on 2026-12-21. The search found no Kaggle or GitHub dataset with all four classes, bounding boxes and a stated licence. Roboflow Universe pages refuse automated reading (HTTP 403), so Roboflow facts below come from search snippets and are marked *unverified*. Nothing was downloaded. A dataset licence on a page is not proof that the uploader held the rights to every image.

## Candidates (at most five)

| # | Candidate and source | Provenance | Licence | Classes | Volume and annotations | YOLO fit |
|---|---|---|---|---|---|---|
| 1 | [Industrial Datasets Inc. "visiondatasets - Screws, Nuts, Bolts & Washers"](https://studio.edgeimpulse.com/public/722959/live) (Edge Impulse project 722959) | Published by a dataset vendor under its own account | BSD 3-Clause Clear, read on the page (a software licence applied to data) | bolt, nut, screw, washer | 400 images, 400 boxes, exactly 100 per class, one object per image, no split (all read from the project page and its public API) | Boxes available as JSON; conversion to YOLO needed |
| 2 | [Roboflow "mechanical fasteners" (capstone-19miv)](https://universe.roboflow.com/capstone-19miv/mechanical-fasteners) | User upload, source of images unknown | CC BY 4.0 per search snippet, *unverified* | screw, bolt, nut, washer | about 983 images, boxes, *unverified* | Native YOLO export; same provenance weakness as ARG_FIXINGS_3 |
| 3 | [MVTec Screws](https://www.mvtec.com/company/research/datasets/mvtec-screws) | Original publisher, peer-reviewed benchmark (IJCV) | CC BY-NC-SA 4.0, non-commercial, read on the page | 13 types of screws and nuts, no washer or bolt class stated | 384 images, 4,426 oriented boxes | HALCON or COCO-like format; oriented boxes need conversion; class remapping needed |
| 4 | [Mendeley Data kg6gc5sx7y, bolts in steel connections](https://doi.org/10.17632/kg6gc5sx7y.1) | Research authors, DOI, article submitted (not yet published) | CC BY 4.0, read via the Mendeley API | bolts only (as described) | boxes, volume not stated | Native YOLOv8 |
| 5 | [Mendeley Data cxnj6cp4rb, SDNET 2025 defective bolts and nuts](https://doi.org/10.17632/cxnj6cp4rb.1) | Research authors, DOI | CC BY 4.0, read via the Mendeley API | bolt/nut defect states (loose, missing, corroded), cracks | 826+ images, boxes and masks | CSV/JSON, conversion needed; no screw or washer |

## Selection

**Candidate 1 is the best fit for a Colab feasibility pilot**: it is the only verified source with exactly the four target classes, boxes, balanced classes and an explicit licence text, from a publisher rather than an anonymous re-upload. It is a conditional choice:

1. Ask the publisher to confirm that the BSD 3-Clause Clear notice applies to the images and annotations and allows the intended academic use; record the answer before any download.
2. One object per image means it can only show that a detector learns the four appearances, not that it handles cluttered multi-object scenes. Evaluation must not use a split of the same dataset as the only evidence; hold out images from the project's own webcam capture (see the remediation plan) for any claim about real scenes.
3. Create the split by physical part before training; the source gives none.

Candidate 3 is the strongest scientific source but its non-commercial licence and missing washer/bolt classes make it a complement for academic benchmarking, not the base. Candidates 4 and 5 are well licensed but cover other tasks. Candidate 2 repeats the unresolved Roboflow rights problem. No training is authorised by this document; the YOLO pilot gate stays NO-GO until rights, split and sign-off criteria in [l15c-yolo-pilot-gate.md](l15c-yolo-pilot-gate.md) are met for the chosen dataset.

> **Correction (see [l15c-edge-impulse-722959.md](l15c-edge-impulse-722959.md)):** candidate 1 consists of synthetic images of about 96 x 96 px, one object each, with file names that repeat across classes and a licence scope over the data that is not confirmed. It is retained only for a pipeline pilot, not as a source of evidence about real fasteners.

> **Later (see [l15c-real-dataset-strategy.md](l15c-real-dataset-strategy.md)):** real-photograph sources were searched again; the webcam set is the base and external sets are optional, gated pre-training material.
