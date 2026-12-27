# 15.6.3-r5.20.19

## Image-bearing generation requests

Open **Cloud routing → Combined models → Edit endpoints**. Bind the model you want to use under **Image editing**, then choose how generation requests that carry an image are handled. The edit route uses that binding even if generation uses another provider. **Require a source image** is available for edit-only clients and stops image-less calls before inference.

Tank can inspect attached image bytes and explicit image URL or data fields in an incoming request. For an image uploaded to a chat interface, the client must pass the image to the router as part of the API call.

## Image presets

Open **Admin → Image presets**. Five editable presets are available after upgrade. Choose a starter or add a preset. Choose whether Tank should retain the delivered size, fit to the request size, or use a fixed canvas. Set crop or padding, enlargement, output format and quality, sharpening, and optional EXIF metadata using form controls. A separate configured upscaler is optional. Preview the preset on the built-in sample. **Edit this preset with AI** fills the controls for review.

Assign a preset to a Tank model using **Edit endpoints**, or set an account-wide default in the preset editor. Presets process the provider's result just before delivery.

Image measurements supplied to the provider are set in **Admin → Settings → Image metadata**. Output resize and EXIF are set in **Image presets**.
