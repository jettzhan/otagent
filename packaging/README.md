# 打包与分发（免 Python 环境）

目标：让用户不需要安装 Python，直接通过系统包管理器或安装程序获得 `otagent`。

实现方式：用 **PyInstaller** 把 CPython 解释器、全部依赖和 `otagent` 代码打进一个独立运行目录（onedir），再分别打包成：

| 平台 | 产物 | 工具 |
|---|---|---|
| Debian / Ubuntu | `otagent_<version>_amd64.deb`、`otagent_<version>_arm64.deb` | nFPM |
| RHEL / Fedora / openSUSE | `otagent-<version>-1.x86_64.rpm`、`...aarch64.rpm` | nFPM |
| Windows | `otagent-<version>-setup-x64.exe`（安装器）、`otagent-<version>-windows-x64.zip`（便携版） | PyInstaller + Inno Setup |

所有产物由 `.github/workflows/release.yml` 在推送 `v*` 标签时自动构建并附加到 GitHub Release。

## 文件说明

- `packaging/entry.py` — PyInstaller 入口脚本（调用 `otagent.cli.main:main`）
- `packaging/otagent.spec` — PyInstaller 配置；对四个协议驱动执行 `collect_all`，并用 `collect_submodules("otagent")` 处理 `importlib` 懒加载（`otagent/api/factory.py`）
- `nfpm.yaml` — 同时生成 `.deb` 与 `.rpm`
  - 安装布局：程序在 `/opt/otagent/`，`/usr/bin/otagent` 为符号链接
  - 文档：`/usr/share/doc/otagent/`
- `packaging/windows/otagent.iss` — Inno Setup 脚本；安装到 `Program Files\otagent` 并写入系统 `PATH`
- `.github/workflows/release.yml` — 构建矩阵：Linux amd64 / arm64 + Windows x64

## 本地构建

```bash
# 1. 安装依赖
pip install -e . pyinstaller==6.22.3

# 2. 构建独立目录（Linux / Windows 通用）
pyinstaller --noconfirm --clean packaging/otagent.spec
./dist/otagent/otagent version        # Linux
# .\dist\otagent\otagent.exe version  # Windows

# 3. Linux 包
VERSION=0.1.0 ARCH=amd64 nfpm package --config nfpm.yaml \
  --packager deb --target dist/otagent_0.1.0_amd64.deb
VERSION=0.1.0 ARCH=amd64 nfpm package --config nfpm.yaml \
  --packager rpm --target dist/otagent-0.1.0-1.x86_64.rpm

# 4. Windows 安装器（在仓库根目录）
iscc /DAppVersion=0.1.0 packaging\windows\otagent.iss
```

`ARCH` 使用 Go 风格命名：`amd64` / `arm64`（nFPM 会自动转换成 deb/rpm 各自架构名）。

验证包：

```bash
dpkg-deb -I dist/otagent_0.1.0_amd64.deb
dpkg-deb -c dist/otagent_0.1.0_amd64.deb
rpm -qlp dist/otagent-0.1.0-1.x86_64.rpm
```

## 关键注意事项

### 1. 动态导入必须显式收集
协议驱动通过 `importlib.import_module()` 懒加载，PyInstaller 不会自动发现；除此之外 `pymodbus`、`asyncua`、`bacpypes3`、`snap7` 也有运行时动态导入/数据文件。`otagent.spec` 已用 `collect_all` + `collect_submodules` 处理。新增协议或驱动时，记得加入 `THIRD_PARTY` 列表。

### 2. glibc 基线
PyInstaller 产物依赖构建机的 glibc。当前 workflow 使用 `ubuntu-22.04`（amd64，glibc 2.35）与 `ubuntu-24.04-arm`（arm64，glibc 2.39），意味着：

- amd64 包支持 Ubuntu 22.04+、Debian 12+、RHEL 9+ 等
- arm64 包要求 glibc ≥ 2.39（Ubuntu 24.04+）

如需支持更老的发行版（Debian 10+/RHEL 8+，glibc 2.28），把 Linux job 改为在 `quay.io/pypa/manylinux_2_28_x86_64` / `quay.io/pypa/manylinux_2_28_aarch64` 容器内构建，并统一使用容器内的 `/opt/python/cp311-cp311/bin/python`。两边 runner 也应使用相同基线。

### 3. 包签名与仓库
- **APT**：每个 Release 需 GPG 签名（`Release.gpg` / `InRelease`）；可用 `reprepro` 或 `aptly` 生成仓库目录，托管到 GitHub Pages 或对象存储，用户通过 `signed-by=/etc/apt/keyrings/otagent.gpg` 配置源。
- **RPM**：用 `rpmsign --addsign` 签名，`createrepo_c` 生成仓库元数据，用户通过 `.repo` 文件安装。
- **Windows**：建议对 `otagent.exe` 与安装器签名（Azure Trusted Signing 或 EV 证书），减少 SmartScreen 警告。安装器本身已生成；后续可提交到 `winget-pkgs`，或提供 Scoop manifest。

### 4. 包内容与体积
- onedir 约 120 MB（未压缩），deb/rpm 压缩后通常 30–50 MB；比 onefile 启动快（启动时无需解压到 `/tmp`），更适合被 agent 频繁调用。
- 可在 spec 的 `excludes` 中继续裁剪未使用的模块（如 `pydoc`、`unittest`）以减小体积，但改动后务必跑冒烟测试。

### 5. 运行时依赖
- Linux：仅需基础 `glibc`；不依赖系统 Python，也不依赖 `snap7` 等系统库（当前 `python-snap7` 为纯 Python 实现，已包含在包内）。
- Windows：仅需系统自带运行库；安装器不会检测 Python。
- 若未来引入需要系统共享库的驱动（例如串口需 `libudev`/`libusb`），在 `nfpm.yaml` 中通过 `depends` 声明，并在 Windows 安装器中随包提供 DLL。

### 6. 发布流程
1. 修改版本号（`pyproject.toml` 与 `otagent/__init__.py` 保持同步）
2. 提交并打标签：`git tag v0.1.0 && git push origin v0.1.0`
3. 等待 `Release Packages` workflow 完成，Release 页面会自动附上 `.deb`、`.rpm`、Windows 安装器与便携 zip
4. 首次发布后，可在主 README 的安装章节补充各平台包安装方式
