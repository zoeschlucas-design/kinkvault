# FSRCNN 2× model

The bundled TensorFlow graph comes from the [FSRCNN TensorFlow implementation](https://github.com/Saafke/FSRCNN_Tensorflow/tree/6a4812c4ef1c4f5947d79beafa32a05a6eb4a94d), commit `6a4812c4ef1c4f5947d79beafa32a05a6eb4a94d`, file `models/FSRCNN_x2.pb`. It is unmodified and distributed with its Apache-2.0 license. The inference script verifies its SHA-256 before loading it.

FSRCNN learns to upscale luminance. OpenCV handles conversion and chroma interpolation. Video inference applies the same network independently to each frame. FFmpeg encodes the enhanced picture and copies compatible audio tracks. This model does not learn from adjacent video frames.
