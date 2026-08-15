# Image rules for Gemini image flows (emergentintegrations)
- Accepted MIME types for image INPUT: image/jpeg, image/png, image/webp only.
- Animated images: extract frame 1 only.
- Resize before base64 encoding (avoid multi-MB payloads) — code uses thumbnail((768,768)).
- Never send blank/solid-colour images.
- Nano Banana OUTPUT (gemini-3.1-flash-image-preview) may return JPEG bytes; server detects PNG vs JPEG by header and stores accordingly.
- NEVER log full base64 strings (context blowup) — only first ~10 chars.
