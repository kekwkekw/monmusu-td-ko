// Offline, offscreen hardware decode. Build as a DLL against the Windows SDK.
// Upload only mip 0, use integer texel coordinates, preserve the source row order.
#include <d3d11.h>
#include <d3dcompiler.h>
#include <wrl/client.h>
#include <cstdint>
#include <cstring>
#include <new>

using Microsoft::WRL::ComPtr;
#define CHECK(expr) do { HRESULT hr_ = (expr); if (FAILED(hr_)) return hr_; } while (0)

namespace {
const char shaders[] = R"HLSL(
float4 VS(uint id : SV_VertexID) : SV_POSITION {
    return float4(id == 1 ? 3 : -1, id == 2 ? -3 : 1, 0, 1);
}
Texture2D<float4> inputImage : register(t0);
float4 PS(float4 p : SV_POSITION) : SV_Target {
    return inputImage.Load(int3(int2(p.xy), 0));
}
)HLSL";

struct Decoder {
    ComPtr<ID3D11Device> device;
    ComPtr<ID3D11DeviceContext> ctx;
    ComPtr<ID3D11VertexShader> vs;
    ComPtr<ID3D11PixelShader> ps;
    HRESULT init(DXGI_ADAPTER_DESC* info, LARGE_INTEGER* driver, UINT vendor) {
        ComPtr<IDXGIAdapter1> selected;
        if (vendor) {
            ComPtr<IDXGIFactory1> factory;
            CHECK(CreateDXGIFactory1(IID_PPV_ARGS(&factory)));
            for (UINT i=0; ; ++i) {
                DXGI_ADAPTER_DESC1 desc={};
                CHECK(factory->EnumAdapters1(i, selected.ReleaseAndGetAddressOf()));
                CHECK(selected->GetDesc1(&desc));
                if (desc.VendorId==vendor && !(desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE)) break;
            }
        }
        CHECK(D3D11CreateDevice(selected.Get(), selected ? D3D_DRIVER_TYPE_UNKNOWN : D3D_DRIVER_TYPE_HARDWARE, nullptr, 0,
              nullptr, 0, D3D11_SDK_VERSION, &device, nullptr, &ctx));
        ComPtr<IDXGIDevice> dxgi;
        ComPtr<IDXGIAdapter> adapter;
        CHECK(device.As(&dxgi));
        CHECK(dxgi->GetAdapter(&adapter));
        CHECK(adapter->GetDesc(info));
        if (FAILED(adapter->CheckInterfaceSupport(__uuidof(IDXGIDevice), driver)))
            driver->QuadPart = 0;
        ComPtr<ID3DBlob> vertex, pixel;
        CHECK(D3DCompile(shaders, sizeof(shaders)-1, nullptr, nullptr, nullptr,
                         "VS", "vs_4_0", 0, 0, &vertex, nullptr));
        CHECK(D3DCompile(shaders, sizeof(shaders)-1, nullptr, nullptr, nullptr,
                         "PS", "ps_4_0", 0, 0, &pixel, nullptr));
        CHECK(device->CreateVertexShader(vertex->GetBufferPointer(), vertex->GetBufferSize(), nullptr, &vs));
        CHECK(device->CreatePixelShader(pixel->GetBufferPointer(), pixel->GetBufferSize(), nullptr, &ps));
        ctx->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
        ctx->VSSetShader(vs.Get(), nullptr, 0);
        ctx->PSSetShader(ps.Get(), nullptr, 0);
        return S_OK;
    }
    HRESULT decode(UINT w, UINT h, int format, const BYTE* raw, size_t length, BYTE* rgba, size_t capacity) {
        if (!raw || !rgba || !w || !h || w>16384 || h>16384 || capacity<size_t(w)*h*4)
            return E_INVALIDARG;
        DXGI_FORMAT fmt;
        UINT bytes;
        switch(format) {
        case  4: fmt=DXGI_FORMAT_R8G8B8A8_UNORM; bytes=4; break;
        case 10: fmt=DXGI_FORMAT_BC1_UNORM; bytes=8; break;
        case 12: fmt=DXGI_FORMAT_BC3_UNORM; bytes=16; break;
        default: return E_INVALIDARG;
        }
        const UINT block = format==4 ? 1 : 4;
        UINT nx=(w+block-1)/block, ny=(h+block-1)/block;
        if (length<size_t(nx)*ny*bytes) return E_INVALIDARG;
        D3D11_TEXTURE2D_DESC desc = {};
        desc.Width=nx*block; desc.Height=ny*block;
        desc.MipLevels=desc.ArraySize=desc.SampleDesc.Count=1;
        desc.Usage=D3D11_USAGE_IMMUTABLE;
        desc.Format=fmt;
        desc.BindFlags=D3D11_BIND_SHADER_RESOURCE;
        D3D11_SUBRESOURCE_DATA data = {raw,nx*bytes,0};
        ComPtr<ID3D11Texture2D> texture, target, staging;
        ComPtr<ID3D11ShaderResourceView> srv;
        ComPtr<ID3D11RenderTargetView> rtv;
        CHECK(device->CreateTexture2D(&desc,&data,&texture));
        CHECK(device->CreateShaderResourceView(texture.Get(),nullptr,&srv));
        desc.Width=w; desc.Height=h;
        desc.Format=DXGI_FORMAT_R8G8B8A8_UNORM;
        desc.Usage=D3D11_USAGE_DEFAULT;
        desc.BindFlags=D3D11_BIND_RENDER_TARGET;
        CHECK(device->CreateTexture2D(&desc,nullptr,&target));
        CHECK(device->CreateRenderTargetView(target.Get(),nullptr,&rtv));
        desc.Usage=D3D11_USAGE_STAGING;
        desc.BindFlags=0; desc.CPUAccessFlags=D3D11_CPU_ACCESS_READ;
        CHECK(device->CreateTexture2D(&desc,nullptr,&staging));
        D3D11_VIEWPORT viewport={0,0,float(w),float(h),0,1};
        ctx->RSSetViewports(1,&viewport);
        ctx->PSSetShaderResources(0,1,srv.GetAddressOf());
        ctx->OMSetRenderTargets(1,rtv.GetAddressOf(),nullptr);
        ctx->Draw(3,0);
        ID3D11ShaderResourceView* empty=nullptr;
        ctx->PSSetShaderResources(0,1,&empty);
        ctx->OMSetRenderTargets(0,nullptr,nullptr);
        ctx->CopyResource(staging.Get(),target.Get());
        D3D11_MAPPED_SUBRESOURCE read={};
        CHECK(ctx->Map(staging.Get(),0,D3D11_MAP_READ,0,&read));
        for (UINT y=0;y<h;++y)
            std::memcpy(rgba+size_t(y)*w*4, static_cast<BYTE*>(read.pData)+size_t(y)*read.RowPitch, w*4);
        ctx->Unmap(staging.Get(),0);
        return S_OK;
    }
};
}

extern "C" __declspec(dllexport) HRESULT create_decoder(Decoder** ptr, wchar_t* name,
                                                       UINT* vendor, UINT* id, uint64_t* version) {
    if (!ptr || !name || !vendor || !id || !version) return E_INVALIDARG;
    *ptr=nullptr;
    auto d=new(std::nothrow) Decoder;
    if (!d) return E_OUTOFMEMORY;
    DXGI_ADAPTER_DESC desc={};
    LARGE_INTEGER driver={};
    auto result=d->init(&desc,&driver,*vendor);
    if (FAILED(result)) { delete d; return result; }
    std::memcpy(name,desc.Description,sizeof(desc.Description));
    *vendor=desc.VendorId; *id=desc.DeviceId;
    *version=driver.QuadPart;
    *ptr=d;
    return S_OK;
}
extern "C" __declspec(dllexport) HRESULT read_texture(Decoder* ptr, UINT w, UINT h, int format,
        const BYTE* raw, size_t length, BYTE* rgba, size_t capacity) {
    return ptr ? ptr->decode(w,h,format,raw,length,rgba,capacity) : E_POINTER;
}
extern "C" __declspec(dllexport) void close_decoder(Decoder* ptr) { delete ptr; }
