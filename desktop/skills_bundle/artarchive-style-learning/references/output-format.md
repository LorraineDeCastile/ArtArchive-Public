# output/analysis.json 字段

```json
{
  "schema": "artarchive.style.analysis/1",
  "summary": "两三句话概括这个系列的审美取向",
  "role_types": [{"role": "角色文件夹名", "type": "角色定位", "note": "简述"}],
  "rules": [{
    "id": "short-english-name",
    "chapter": "face",
    "chapter_title": "",
    "title": "一句话规范，不超过 30 个字",
    "guidance": "可执行的做法，写清程度",
    "scope": "series",
    "applies_when": "在什么角色定位、场景、材质或阶段下成立",
    "not_when": "什么情况下不应套用",
    "roles": ["角色文件夹名"],
    "evidence": ["q0123456789"],
    "works": ["w01"],
    "confidence": "high",
    "needs_owner": ""
  }],
  "conflicts": [{"evidence": ["q…", "q…"], "note": "矛盾在哪里", "question": "需要她回答的问题"}]
}
```

- `id`：小写字母、数字和连字符，2–41 个字符，同一系列内保持稳定（再次分析时同一条规范沿用同一个 id，用户的决定才能延续）。
- `chapter`：任务包 `input/catalog.json` 列出的章节 key，或 `other`（此时填 `chapter_title`）。
- `scope`：`series` / `role` / `once`。
- `evidence`：`input/comments.json` 中的 `id`。任务包之外的编号会被丢弃。
- `works`：`input/works.json` 中的 `id`。
- `needs_owner`：非空时，这条规范先交给用户确认。没有已采用意见作依据时必须填写。
- ArtArchive 不读取任何「是否采用」「是否确立」之类的字段；这些只由档案记录和用户决定。
