# Local passive liveness demo: component review

Selected: Intel Open Model Zoo `anti-spoof-mn3` ONNX model, derived from
`kprokofi/light-weight-face-anti-spoofing`. Intel identifies the original as
MIT licensed. The model manifest identifies the exact ONNX download, size and
SHA-384; `scripts/init_liveness_model.py` pins and verifies all three. The
original project's licence notice must accompany redistribution of the model.
The ONNX file is kept in ignored `.local/liveness/`, not Git.

Sources: https://github.com/openvinotoolkit/open_model_zoo/blob/master/models/public/anti-spoof-mn3/README.md
https://raw.githubusercontent.com/openvinotoolkit/open_model_zoo/master/models/public/anti-spoof-mn3/model.yml
https://www.intel.com/content/www/us/en/support/articles/000102082/software/development-software.html
https://github.com/kprokofi/light-weight-face-anti-spoofing/blob/master/LICENSE

Runtime: server-side ONNX Runtime CPU, OpenCV face detection, Pillow image
decode, bounded JPEG capture from Android Flutter camera. Input is a single
128×128 RGB face crop normalized with the model card's channel mean and scale.
Output is the model's real/spoof probability, with a conservative demo threshold.
The model is passive single-image anti-spoofing. It has no timed motion or
challenge-response and does **not** match a person to an identity record. The
original repository reports cross-dataset limitations; no local accuracy,
demographic fairness or presentation-attack evaluation has been performed.
This cannot be used alone for account-holder authentication or to authorize a
transfer. A separately authenticated, trusted account-holder factor and
validated identity binding are required before such use.

The capture endpoint accepts only JPEG with a 2 MiB body cap, bounded pixel
dimensions, one face and a short-lived owner-scoped single-use attempt. The
image is processed in memory and not persisted, logged or published. Only a
coarse assessment and safe reason are saved. Model failure is inconclusive.
This is a local demonstration, not a production biometric assurance claim.

The model is pinned to Intel's 2022.1 artifact; the demo makes no claim about
ongoing upstream model updates. `Silent-Face-Anti-Spoofing` was also considered,
but this selection had a clearer upstream model manifest and an Intel statement
about the original weight licence. The local server uses CPU inference, and the
Flutter camera package supports Android capture. Tests that require the ignored
model file skip on a fresh checkout until the verified setup script is run.

The backend has an eight-second assessment deadline and caps ONNX inference at
two CPU threads per session; creation is limited to ten attempts per owner per
hour. A timeout or process crash leaves an attempt consumed or expiring, never
successful by default. Android's camera plugin writes a temporary app-cache
photo; the app deletes it after each completed capture attempt. If the app is
killed mid-capture, Android cache cleanup may be needed. No phone camera or
real presentation attack was tested in this workspace.
