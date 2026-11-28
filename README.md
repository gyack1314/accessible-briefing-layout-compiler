# 科研发布语言的双媒介阅读编译

触读页使用合成的文本单元格。读屏预览使用带段落和引用的顺序文本，无需物理点显器或语音服务。

row_height 是触读行数。无物理格约束的段可由实现选择合适的行数。条件 only 表示对象只直接用于指定媒介，替代对象通过声明关联。涉及页码和朗读序号的查询来自 profiles。

## 本地资料

资料目录为 inputs。文本均采用 UTF-8。源文件保留研究组的记法，JSON 文件提供设备能力、演练数据或操作记录，具体文件可用资料清点命令查询。

## 编译器（dualpub）

同一份 `.read` 描述源编译出两份可检查的产物：触读分页与语音朗读序列。

- 源身份只有 `文档::对象`；页号、朗读序号是编译产物，不进入身份。
- `only <媒介>` 控制可见作用域；不可见时只能走作者显式声明的
  `alt ... for <媒介>`，无可用替代报 E100，替代本身不可读报 E101。
- 参考编号按身份登记，`profiles.pinned` 中的受保护编号跨版本永不重分。
- 再编译时若旧阅读位置上的对象身份已变，报 E500 陈旧引用。

诊断代码：E100 不可用 / E101 替代不可读 / E102 名称无法解析 / E103 单位未声明 /
E200 引用无限绕行 / E300 同名可见定义 / E400 版面冲突 / E401 超行宽 /
E500 陈旧引用 / W600 开场段超长。

## 本机运行

兼容 Python 3.11，仅使用标准库。清点工具检查资料完整性并列出来源文件。

```sh
python3 inventory.py inputs
python3 -m unittest discover -s tests -v
```

编译与核对（隔离模式，输出全部落在本地目录）：

```sh
# 编译触读页与语音序列
python3 -I compile.py compile inputs inputs/profiles.json out brief \
    --sources sources/brief.read sources/plots.read \
    --media tactile speech

# 在发布版中查找受保护编号的阅读位置
python3 -I compile.py locate out R18

# 从任一媒介表示回溯原声明与替代理由
python3 -I compile.py trace out plots::contour
```

每次编译在 `out/builds/<指纹>/` 下写入 `speech.txt`、`tactile.txt`（或
`compact.txt`）与 `build.json`；编号登记在 `out/registry.json`。编译存在错误
诊断时退出码为 2，警告不阻断。
