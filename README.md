# Pollinations AI for Blender

[![Made with pollinations.ai](https://raw.githubusercontent.com/pollinations/pollinations/main/packages/ui/src/brand/badge-made-with.svg)](https://pollinations.ai/?ref=badge)

A Blender 4.2+ extension (add-on) that generates textures, reference images and
world backgrounds from a text prompt with [Pollinations](https://pollinations.ai)
models, directly from the 3D Viewport sidebar (N panel).

Requests run in a background thread, so Blender stays responsive. Images are
packed into your `.blend` file. Every user signs in and pays from their own
Pollinations balance (Pollinations Pay device flow). The default model works
with Quest credit.

Built for Pollinations Quest [#22484](https://github.com/pollinations/pollinations/issues/22484).

![Workflow diagram](assets/workflow.svg)

*Diagram of the workflow. See the step-by-step guide below.*

## Features

- **Texture on Active Object** – generates an image and wires it into the active
  mesh material (Principled BSDF > Base Color). A material is created if needed.
- **Reference Image** – adds the image as an Image Empty near the active camera,
  ready to model from.
- **World Background** – creates a new world with the image as an equirectangular
  environment background.
- **Sign in with Pollinations** – browser sign-in with your own balance. The
  returned user key (`sk_...`) is stored in Blender preferences only.
- **Model list from the API** – loads image models from
  <https://gen.pollinations.ai/models>. The default `black-forest-labs/flux.1-schnell`
  works with Quest credit. Paid-only models are marked `(paid)`.
- **Non-blocking** – the HTTP request, sign-in polling and model refresh run in
  background threads. A timer applies the result on Blender's main thread.
- **Seed control** – use `-1` for a random seed. The used seed is shown in the
  status box so you can repeat a result.
- **Packed images** – generated images are packed into the `.blend` file.
- Optional App Key (`pk_...`) in the add-on preferences for attribution and
  developer earnings. Sign-in and generation work without one.

## Requirements

- Blender 4.2 or newer.
- A Pollinations account. Free Quest balance works. Models marked `(paid)`
  need paid credit.
- An internet connection.

## Install

1. Get the extension zip in one of these ways:
   - Download this repository as a ZIP (green **Code** button >
     **Download ZIP** on GitHub).
   - Or clone the repository and build the package with Blender 4.2+:

     ```bash
     blender --command extension build
     ```

     This creates a zip next to the manifest (for example
     `pollinations_for_blender-1.0.0.zip`).
2. In Blender, open **Edit > Preferences > Extensions**.
3. Open the menu in the top-right corner and choose **Install from Disk...**.
4. Select the zip file. Make sure **Pollinations AI** is enabled.
5. In the 3D Viewport press **N** and open the **Pollinations** tab. If the tab
   is not visible, right-click a tab header and enable **Pollinations**, or
   restart Blender.

## Sign in (Bring Your Own Pollen)

The extension uses the Pollinations Pay device flow, so you sign in with your
own account and requests use your own balance.

1. In the **Account** box, press **Sign in with Pollinations**.
2. Your browser opens `enter.pollinations.ai/device` with a code. If the browser
   does not open, copy the code from the panel and press **Open Sign-in Page**.
3. Approve the request in the browser. The panel shows **Signed in as ...** and
   loads the model list. The key is saved in the masked **Key** field in Blender
   preferences and is never written into the `.blend` file or the repository.
4. To check your balance or top up, press **Keys / Balance**. You can also
   paste a key from <https://enter.pollinations.ai/keys> into the **Key** field.

Notes:

- Device flow needs no App Key. To show the app name on the consent screen and
  earn developer credit, open **Edit > Preferences > Add-ons > Pollinations AI**
  and enter a publishable App Key (`pk_...`) in **App Key (optional)**. The
  redirect hostname is shown without one.
- User-authorized keys last 7 days by default and can be revoked in your
  Pollinations dashboard at any time. Run sign-in again when the key expires.
- `POLLINATIONS_API_KEY` in the environment is used when the Key field is empty.

## Workflow 1: Texture on an object

1. Select a mesh object in the 3D Viewport. The mesh needs a UV map.
2. Open the **Pollinations** tab in the N panel.
3. Write a prompt, for example `seamless stylized bark texture, top-down`.
4. Pick a **Model**. The default is `black-forest-labs/flux.1-schnell` (safe
   for Quest credit). Press the refresh button next to the model list to load
   all image models from `gen.pollinations.ai/models`.
5. Set **W** and **H** (pixels, 64 to 2048), and optionally a **Seed**.
6. Set **Use as** to **Texture on Active Object**.
7. Press **Generate**. The status box shows progress and Blender stays
   responsive.
8. When the request finishes, the image is packed and connected to the Base
   Color input of the object's material. The status box shows the seed used.

## Workflow 2: Reference image

1. Put the 3D Viewport in camera view if you use a camera.
2. Write a prompt and choose a model and size.
3. Set **Use as** to **Reference Image**.
4. Press **Generate**. The result is added as an Image Empty 5 units in front of
   the active camera, or above the 3D cursor when the scene has no camera. The
   image is packed and the empty is selected, so you can move or scale it.

## Workflow 3: World background

1. Write an equirectangular prompt, for example
   `panorama of a calm forest at sunrise, 360 equirectangular`.
2. Set **Use as** to **World Background** (1024 x 512 or 2048 x 1024 works well).
3. Press **Generate**. A new world named **Pollinations World** is created with
   an Environment Texture (Equirectangular projection) linked to the
   Background shader, and assigned to the scene.

The result is an LDR image, not a real HDR environment. It is a quick
background and lighting reference.

## Screenshots from the GUI test

These screenshots come from Blender 5.3.1 with the extension installed in an
isolated profile. The test used two real generations with
`black-forest-labs/flux.1-schnell`.

![Pollinations tab in the 3D Viewport sidebar](assets/screenshots/01_panel.png)

*The Pollinations tab in the N-panel of the 3D Viewport. The API key is loaded
(masked) and a UV sphere is ready for the texture workflow.*

![Pollinations panel with prompt and model](assets/screenshots/02_prompt_model.png)

*Detail of the N-panel with the texture prompt
`seamless teal and ochre tile pattern, top-down` (W/H 512, seed 618) and the
model `black-forest-labs/flux.1-schnell`. The sidebar is narrow, so long fields
are shortened in the panel; the model shows as `black-fore...1-schnell`.*

![Generated texture and world in the 3D Viewport](assets/screenshots/03_result.png)

*After two generations (texture seed 618, world seed 707): the sphere uses the
generated teal and ochre tile texture, and the viewport shows the generated
desert world background.*

## Model list and credits

- Image models come from the live endpoint <https://gen.pollinations.ai/models>.
  The list is filtered to image models, cached in the Blender config folder
  (`pollinations_for_blender/models.json`), and sorted with the default and free
  models first.
- Models with `paid_only` are shown with `(paid)` and need paid credit. Other
  models work with Quest balance.
- Generation uses `GET https://gen.pollinations.ai/image/{prompt}` with
  `model`, `width`, `height` and optional `seed` parameters, and the key in the
  `Authorization: Bearer ...` header.

## Limitations

- 3D generation (`/3d/{prompt}`) is not included. Every 3D model needs paid
  balance; Quest balance cannot pay for it (HTTP 402).
- Textures use the mesh UV map. Meshes without a UV map need one first.
- A model that returns SVG is rejected, because Blender cannot load SVG as an
  image texture.
- The extension is not yet listed on <https://extensions.blender.org>. Install
  it from disk for now.
- A generated world background is a flat LDR panorama, not an HDRI.

## Troubleshooting

- **HTTP 401** – The key is missing or expired. Press **Sign in** again, or paste
  a fresh key from <https://enter.pollinations.ai/keys>.
- **HTTP 402** – Not enough balance for that model. Pick a model without
  `(paid)`, or top up via **Keys / Balance** (make sure the Quest balance is
  active for your account).
- **Network error** – Check your internet connection and try again.
- **HTTP 429** – Rate limit. Wait a moment and press **Generate** again.
- **Image generated but the target object is gone** – The image is still loaded
  as a packed datablock named `Pollinations ...` in the Image Editor.

## Project files

| File | Purpose |
|------|---------|
| `__init__.py` | Blender UI panel, operators, preferences, background jobs, scene apply logic |
| `api.py` | Pollinations HTTP helpers (models, image, device sign-in), no `bpy` import |
| `blender_manifest.toml` | Blender extension manifest (Blender 4.2+, `add-on`) |
| `assets/workflow.svg` | Workflow diagram used in this README |
| `assets/real_texture_render.png` | Background-mode test render with a generated texture and world |
| `assets/screenshots/` | GUI screenshots used in this README |
| `LICENSE` | GNU General Public License v3.0 or later |

## Testing status

Tested with Blender 5.3.1 and Blender 4.2.23 LTS (portable Windows builds):

- `blender --command extension validate` passes on both versions.
- `blender --command extension build` creates `pollinations_for_blender-1.0.0.zip`.
- `blender --command extension install-file -r user_default -e <zip>` installs
  and enables the extension in an isolated profile on both versions.
- The extension enables cleanly. The panel, operators and scene properties
  register.
- A user API key was loaded into the add-on preferences. The account check
  (`/api/device/userinfo`) returned the user name. With no key, **Generate**
  stops with "Sign in or paste an API key first".
- Real image requests with the default free model
  `black-forest-labs/flux.1-schnell` went through the extension's own operator,
  background worker and result handler:
  - Blender 5.3.1: texture, reference image and world background (3 requests).
  - Blender 4.2.23 LTS: texture and world background (2 requests).
  - **Texture**: the image was packed and wired to the Principled BSDF Base
    Color of a UV sphere. A new `Pollinations Material` was created.
  - **Reference image**: a `Pollinations Reference` Image Empty was created with
    the packed image.
  - **World background**: a new `Pollinations World` was created with an
    equirectangular Environment Texture using the packed image.
- A Cycles CPU test render with the generated texture and the generated world
  background succeeded.
- GUI test in Blender 5.3.1: the extension was installed in an isolated profile,
  the key was loaded into the add-on preferences, and the Pollinations tab was
  used in the 3D Viewport. Two real generations were made (texture and world)
  and the screenshots above were taken with `bpy.ops.screen.screenshot`.
- Live sign-in test in Blender 5.3.1: in the normal user profile, **Sign in
  with Pollinations** opened the Pollinations device approval page in the
  browser ("Allow your device", with a device code, budget and expiry limits,
  and the Generate permission). After approval, the add-on stored the new key
  in Blender preferences, the key worked in Blender, and the panel showed
  "Signed in as Dolfijn004".

![Background-mode test render with a real generated texture and world](assets/real_texture_render.png)

*Background-mode test render (400 x 300, Cycles CPU). The sphere uses a texture
generated by `black-forest-labs/flux.1-schnell` through the extension. The
background is a generated equirectangular world image.*

The extension repository contains no API key.

Not tested yet:

- Blender versions other than 5.3.1 and 4.2.23 LTS.

## Development

```bash
# Check Python syntax
python -m py_compile api.py __init__.py

# Run the plain-Python tests (bpy is stubbed, no Blender needed)
python -m unittest discover -s tests -v

# Validate and build the extension package
blender --command extension validate
blender --command extension build
```

`api.py` has no Blender dependency, so the API helpers can be run and tested
with plain Python 3.11+.

## License

GPL-3.0-or-later. This add-on is free software: you can redistribute it and/or
modify it under the terms of the GNU General Public License as published by the
Free Software Foundation, either version 3 of the License, or (at your option)
any later version. See [LICENSE](LICENSE).
