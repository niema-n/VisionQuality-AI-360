# L15C: licence of the YOLO model retained (checked 2026-12-22)

Retained for the exploration and the qualification: **YOLO26n** through the `ultralytics` package, pinned at **8.4.250**.

## Verified

- The wheel `ultralytics-8.4.250-py3-none-any.whl` (SHA-256 `ad49b91d...39065b6f2`, downloaded from PyPI and read, not installed) declares `License: AGPL-3.0` in its metadata and ships the GNU Affero General Public License v3 text.
- Ultralytics' own pages and the YOLO26 model card list **AGPL-3.0** as the default licence and an **Enterprise License** (paid, custom price) for use that cannot follow the AGPL. Ultralytics states that models trained with its code also fall under the AGPL-3.0 by default ([licence page](https://www.ultralytics.com/license), [licensing FAQ](https://www.ultralytics.com/blog/is-yolo-free-for-commercial-use)). The pretrained COCO weights are distributed under the same AGPL-3.0; the larger Enterprise-only pretrained models are not used here.
- Ultralytics' licensing blog says academic research and fully disclosed non-profit research fit the AGPL-3.0, on the condition that the whole project is published under it, and that research that is not disclosed belongs to the Enterprise licence.
- A maintainer's answer on GitHub ([issue 21505](https://github.com/ultralytics/ultralytics/issues/21505)) goes further than the AGPL text, which triggers its source-offer duty on distribution and on network use: Ultralytics says any use, internal development included, creates a derivative work that must be open-sourced. That is the vendor's interpretation, not a court ruling, but it is the position its Enterprise sales rest on.

Not verified from the sources I could reach: the exact Enterprise terms and price (ask Ultralytics), and the licences of alternative detectors (below).

## What it means for this project

| Situation | Consequence |
|---|---|
| Exploration and the qualification, academic, results shared only as a report | Acceptable under the AGPL-3.0 if you accept to publish the code that uses it (training notebook, tools) under the AGPL-3.0 should you share the work or the model. |
| The model, or a service wrapping it, leaves the project (MS02 serving users, a product, a client) | The AGPL source-offer duty applies to the whole combined work, MS02 code included. The alternatives are an Ultralytics Enterprise licence or a different detector. |
| MVTec-trained weights | Non-commercial in any case (CC BY-NC-SA 4.0 data, share-alike), independent of the code licence. |
| Closed research | Enterprise licence, by Ultralytics' own reading. |

AGPL-3.0 and the non-commercial data licence do not conflict for academic use: both are satisfied by non-commercial, disclosed work.

## Decision to sign (`ultralytics_license_review`)

1. **Accept AGPL-3.0 for the exploration** and for a disclosed academic qualification; keep the weights inside the project; or
2. **Ask Ultralytics for an Enterprise licence** before anything is deployed or kept private; or
3. **Choose a detector under a permissive licence** before the qualification. Candidates to check (not verified here): YOLOX and RF-DETR, both reported as Apache-2.0 by their projects; they would change the notebook and the weights, not the data work.

Recommended: 1 for the exploration (internal, academic, nothing deployed), and decide between 2 and 3 before any model leaves the research stage. The notebook refuses to run until `ultralytics_license_review` is GO, and the weights never go to MS04 from the exploratory run.
