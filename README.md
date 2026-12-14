# AItest · 接口自动化测试

[English](README.en.md) · [MIT](LICENSE)

Parse an API specification, draft pytest cases with an optional model, and inspect the results in HTML.

拿到一份接口文档，先确认有哪些操作和响应，再决定哪些断言值得自动化。AItest 支持 OpenAPI、Markdown 和需求说明，可以检查用例语法、评估断言质量、执行测试并导出结果。

![图书馆示例的 HTML 报告，4 组接口定义和 1 项服务地址检查全部通过。](docs/preview.png)

_图书馆示例的 HTML 报告，4 组接口定义和 1 项服务地址检查全部通过。_

## 先跑一份报告

建议使用 Python 3.12。在仓库根目录执行以下命令，安装依赖后，示例无需模型密钥或后端服务。

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install ".[test]"
aitest parse -i examples/library.yaml
aitest run -t examples/checks --no-open
```

打开 `examples/checks/report.html`。解析器会识别 [图书馆文档](examples/library.yaml) 里的 8 个操作。[示例测试](examples/checks/test_library.py) 分别检查图书、书架、评论、作者的 GET 和 POST 响应定义，再检查示例服务地址。这里验证的是文档约定，实际接口还需要单独联调。

想看失败报告，可以在副本中把其中一个 `200` 改成 `201`，重新运行最后一条命令，查看哪组断言发生了变化。

## 从文档生成测试草稿


通过环境变量设置 AITEST_LLM_BASE_URL、AITEST_LLM_MODEL、AITEST_LLM_API_KEY。默认地址为本机 11434 端口的兼容接口。请按实际模型名配置，模型服务会收到输入文档内容。不要提交密钥、自定义模型配置或真实业务样例。

```sh
aitest generate -i examples/library.yaml --dry-run
aitest generate -i examples/library.yaml -o output
```

dry-run 也会调用模型。先阅读生成的 Python 文件，确认测试目标和副作用，再在隔离环境里执行 `aitest run -t output --no-open`。仅对可信测试代码使用执行和修复功能。使用浏览器功能前运行 `python -m playwright install chromium`。

可选服务通过 `python -m uvicorn aitest.main:app --host 127.0.0.1` 启动，健康检查位于 /health。不要直接开放给其他用户。静态评分只分析语法和断言特征，不能证明待测系统安全。

## 开发自测

```sh
python -m pytest -q tests examples/checks
```

## 许可

本项目采用 [MIT 许可证](LICENSE)。分发时请保留版权和许可声明。
