"""Print pinned training-library versions and run a minimal seven-class CNN pass."""
from __future__ import annotations
import platform
import numpy as np
import onnx
import onnxruntime
import scipy
import sklearn
import torch
from data_tools.train_cnn import SmallFaultCNN

def main():
    print(f"python={platform.python_version()}")
    for name, module in (("numpy",np),("scipy",scipy),("scikit_learn",sklearn),("torch",torch),
                         ("onnx",onnx),("onnxruntime",onnxruntime)):
        print(f"{name}={module.__version__}")
    torch.manual_seed(42)
    model=SmallFaultCNN().eval()
    with torch.no_grad():
        y=model(torch.zeros(2,1,5120,dtype=torch.float32))
    if tuple(y.shape)!=(2,7): raise SystemExit(f"FAIL: unexpected CNN output shape {tuple(y.shape)}")
    print("forward_pass=PASS output_shape=(2, 7)")

if __name__=='__main__': main()
