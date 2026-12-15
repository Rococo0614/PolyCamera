# PolyCamera机械视频

该目录保存从权威SolidWorks总装生成的交付视频和海报。原始逐帧PNG位于被Git忽略的
`outputs/cad_video/`，默认在视频合成成功后删除。

生成v6模式A爆炸结构与三角度观察视频：

```powershell
powershell -ExecutionPolicy Bypass -File hardware/cad/create_polycamera_exploded_video.ps1 -State mode_a
```

如果SolidWorks抓帧已完成而后期合成失败，可保留原始帧并使用`-SkipRender`重试，避免再次打开总装。每次抓帧都会在被忽略的`outputs/cad_video/<design>/solidworks_frame_manifest.json`中记录总装、抓帧脚本、精确帧数和帧集合SHA-256；任一来源或帧变化时`-SkipRender`会拒绝复用。

输出包括：

- `polycamera_concept_v6_mode_a_exploded_overview.mp4`：1920×1080、30 fps、H.264、无音轨；
- `polycamera_concept_v6_mode_a_exploded_overview.poster.png`：零部件识别海报；
- `polycamera_concept_v6_mode_a_exploded_overview.json`：时长、编码和SHA-256记录。

脚本以只读方式打开12组件权威总装，在内存中移动十个OEM组件并关闭文档，不保存爆炸变换到
`SLDASM`。视频用于概念介绍，不表示接头、刚度、布线或加工状态已经发布。

## v7模式A组件讲解

生成固定相机、环灯、前侧斜照灯和七组件转台模块的分离/回装讲解：

```powershell
powershell -ExecutionPolicy Bypass -File hardware/cad/create_polycamera_v7_walkthrough_video.ps1
```

输出包括：

- `polycamera_concept_v7_mode_a_component_walkthrough.mp4`：1920×1080、30 fps、48 s、H.264、无音轨；
- `polycamera_concept_v7_mode_a_component_walkthrough.poster.png`：转台模块爆炸海报；
- `polycamera_concept_v7_mode_a_component_walkthrough.json`：源总装、分镜、编码和SHA-256记录。

脚本只读打开23组件权威总装，在内存中移动组件，并显式隐藏转台段的非模块组件。视频manifest是媒体校验依据；工程边界仍是“官方转台CAD可追溯，自制结构不是加工发布”。
