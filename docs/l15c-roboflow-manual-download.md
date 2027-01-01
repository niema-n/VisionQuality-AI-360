# Manual download of the two Roboflow candidates

Roboflow Universe refuses automated reading, so this is a checklist for a person with a free Roboflow account. Nothing was downloaded; do nothing until the source is approved. Both are community uploads under a CC BY 4.0 label that I could only see in search snippets: the image rights chain is unverified, as it was for ARG_FIXINGS_3.

## Links

| Candidate | Page |
|---|---|
| Fastener Object Detection (automated-disassembly) | <https://universe.roboflow.com/automated-disassembly/fastener-object-detection> |
| mechanical fasteners (capstone) | <https://universe.roboflow.com/capstone-19miv/mechanical-fasteners> |

Version pages follow `<page>/dataset/<n>`; open the dataset tab and use the highest version you see. Direct file links are generated for your session and cannot be prepared in advance.

## Steps

1. **Before downloading, read and save the evidence** (print each page to PDF into `evidence/ms02-l15c/sources/<source_id>/`): the licence label, the owner, the image count, the class list with counts, the upload date, any description of where the images came from, and the version history.
2. **Decide the rights question in writing.** A CC BY label on a community upload does not prove the uploader owned every image. If the description says images were taken from the web or from other datasets, stop: the source stays NO-GO. If the uploader published their own photographs, note that as the basis.
3. **Choose the version carefully.** Roboflow versions may include augmentation and resizing. Prefer a version with no augmentation (augmented copies of train images are duplicates and inflate every metric) and without destructive resizing. If every version is augmented, download the one with the fewest steps and expect `dedup_group_split.py` to merge the copies.
4. **Download:** "Download Dataset", select the YOLOv8 format (or the YOLO format offered), "download zip to computer". Do not use the code snippet, which embeds an API key; never paste that key into a repository or a note.
5. **Record:** `sha256sum <zip>`, the file size, the date and the page URL in `evidence/ms02-l15c/sources/<source_id>/receipt.md`, with the attribution text from the page (owner, title, URL, licence).
6. **Unzip into a new empty folder** outside the repository's tracked paths and run `merge_sources.py inventory <source_id> <folder>`; resolve every reported class (notably `hex-washer`) by looking at about 20 images of that class before editing [external_sources.json](../services/ms02-computer-vision/tools/external_sources.json). 
7. **Stop and report** the inventory and your rights decision; the merge only proceeds with your approval.
