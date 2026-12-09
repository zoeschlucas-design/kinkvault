"""Export the official Real-ESRGAN realesr-general-x4v3.pth (BSD-3) to ONNX.
SRVGGNetCompact copied from xinntao/Real-ESRGAN realesrgan/archs/srvgg_arch.py (BSD-3)."""
import hashlib, sys, torch
from torch import nn
from torch.nn import functional as F

class SRVGGNetCompact(nn.Module):
    def __init__(self, num_in_ch=3, num_out_ch=3, num_feat=64, num_conv=32, upscale=4):
        super().__init__()
        self.upscale = upscale
        self.body = nn.ModuleList([nn.Conv2d(num_in_ch, num_feat, 3, 1, 1), nn.PReLU(num_parameters=num_feat)])
        for _ in range(num_conv):
            self.body.append(nn.Conv2d(num_feat, num_feat, 3, 1, 1))
            self.body.append(nn.PReLU(num_parameters=num_feat))
        self.body.append(nn.Conv2d(num_feat, num_out_ch * upscale * upscale, 3, 1, 1))
        self.upsampler = nn.PixelShuffle(upscale)
    def forward(self, x):
        out = x
        for layer in self.body:
            out = layer(out)
        out = self.upsampler(out)
        return out + F.interpolate(x, scale_factor=self.upscale, mode="nearest")

SRC_SHA = "8dc7edb9ac80ccdc30c3a5dca6616509367f05fbc184ad95b731f05bece96292"
src, dst = sys.argv[1], sys.argv[2]
assert hashlib.sha256(open(src, "rb").read()).hexdigest() == SRC_SHA
net = SRVGGNetCompact()
state = torch.load(src, map_location="cpu")
net.load_state_dict(state.get("params", state), strict=True)
net.eval()
x = torch.rand(1, 3, 64, 64)
torch.onnx.export(net, x, dst, input_names=["input"], output_names=["output"], opset_version=17,
                  dynamic_axes={"input": {2: "h", 3: "w"}, "output": {2: "H", 3: "W"}}, dynamo=False)
import onnxruntime as ort, numpy as np
s = ort.InferenceSession(dst, providers=["CPUExecutionProvider"])
y = s.run(None, {"input": x.numpy()})[0]
print("max diff", float(np.abs(y - net(x).detach().numpy()).max()))
