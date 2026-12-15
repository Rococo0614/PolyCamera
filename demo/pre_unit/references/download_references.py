#!/usr/bin/env python3
"""Download the openly accessible papers used by the opening report and HTML deck.

Bulk files are stored on /mnt/ssd. Closed-access or abstract-only sources remain
in the manifest instead of being fetched from unofficial mirrors.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import time
from urllib.request import Request, urlopen


ROOT = Path("/mnt/ssd/polycamera_offline/references/polarization_opening")
MANIFEST = Path(__file__).with_name("manifest.json")
PRE_UNIT = Path(__file__).resolve().parent.parent
REPO_ROOT = Path(__file__).resolve().parents[3]


SOURCES = [
    # Traditional physical imaging and reflection separation.
    dict(id="farid1999", year=1999, group="traditional", title="Separating Reflections from Images by Use of Independent Component Analysis", filename="farid1999_josa_ica.pdf", url="https://hfarid.org/downloads/publications/josa99.pdf"),
    dict(id="schechner1999", year=1999, group="traditional", title="Polarization-Based Decorrelation of Transparent Layers", filename="schechner1999_iccv_decorrelation.pdf", url="https://webee.technion.ac.il/people/yoav/publications/iccv99polart2.pdf"),
    dict(id="schechner2000", year=2000, group="traditional", title="Polarization and Statistical Analysis of Scenes Containing a Semireflector", filename="schechner2000_josa_semireflector.pdf", url="https://webee.technion.ac.il/people/yoav/publications/polarjosa.pdf"),
    dict(id="schechner2001", year=2001, group="traditional", title="Instant Dehazing of Images Using Polarization", filename="schechner2001_cvpr_instant_dehazing.pdf", url="https://webee.technion.ac.il/people/yoav/publications/hazecvpr.pdf"),
    dict(id="schechner2003", year=2003, group="traditional", title="Polarization-Based Vision Through Haze", filename="schechner2003_haze.pdf", url="https://webee.technion.ac.il/people/yoav/publications/haze_osa.pdf"),
    dict(id="schechner2005", year=2005, group="traditional", title="Recovery of Underwater Visibility and Structure by Polarization Analysis", filename="schechner2005_underwater_visibility.pdf", url="https://webee.technion.ac.il/people/yoav/publications/UWvision_JOE.pdf"),
    dict(id="treibitz2009", year=2009, group="traditional", title="Active Polarization Descattering", filename="treibitz2009_active_descattering.pdf", url="https://webee.technion.ac.il/people/yoav/publications/DescatJ.pdf"),
    dict(id="kong2014", year=2014, group="traditional", title="A Physically-Based Approach to Reflection Separation: From Physical Modeling to Constrained Optimization", filename=None, landing="https://doi.org/10.1109/TPAMI.2013.45", access="closed-or-author-copy-unavailable"),
    dict(id="tyo1996", year=1996, group="traditional", title="Target Detection in Optically Scattering Media by Polarization-Difference Imaging", filename=None, landing="https://doi.org/10.1364/AO.35.001855", access="closed"),
    dict(id="walraven1981", year=1981, group="traditional", title="Polarization Imagery", filename=None, landing="https://doi.org/10.1117/12.7972927", access="closed"),
    dict(id="nayar1997", year=1997, group="traditional", title="Separation of Reflection Components Using Color and Polarization", filename="nayar1997_color_polarization_reflection.pdf", url="https://cave.cs.columbia.edu/old/publications/pdfs/Nayar_IJCV97.pdf"),
    dict(id="atkinson2006", year=2006, group="traditional", title="Recovery of Surface Orientation from Diffuse Polarization", filename="atkinson2006_surface_orientation.pdf", url="https://eprints.whiterose.ac.uk/id/eprint/1998/1/hancocker14.pdf"),

    # Task-specific and physics-guided neural methods.
    dict(id="reflectnet2018", year=2018, group="task-network", title="Separating Reflection and Transmission Images in the Wild", filename="reflectnet2018_eccv.pdf", local="/mnt/ssd/polycamera_offline/cache/papers/reflectnet_eccv2018.pdf"),
    dict(id="lyu2019", year=2019, group="task-network", title="Reflection Separation Using a Pair of Unpolarized and Polarized Images", filename="lyu2019_neurips_reflection_separation.pdf", url="https://proceedings.neurips.cc/paper_files/paper/2019/file/d47bf0af618a3523a226ed7cada85ce3-Paper.pdf"),
    dict(id="lei2020", year=2020, group="task-network", title="Polarized Reflection Removal With Perfect Alignment in the Wild", filename="lei2020_cvpr_polarized_reflection_removal.pdf", url="https://openaccess.thecvf.com/content_CVPR_2020/papers/Lei_Polarized_Reflection_Removal_With_Perfect_Alignment_in_the_Wild_CVPR_2020_paper.pdf"),
    dict(id="multibounce2020", year=2020, group="task-network", title="Reflection Separation via Multi-Bounce Polarization State Tracing", filename="li2020_eccv_multibounce.pdf", url="https://www.ecva.net/papers/eccv_2020/papers_ECCV/papers/123580766.pdf"),
    dict(id="hu2020", year=2020, group="task-network", title="Polarimetric Underwater Image Recovery via Deep Learning", filename=None, landing="https://doi.org/10.1016/j.optlaseng.2020.106152", access="closed"),
    dict(id="iplnet2020", year=2020, group="task-network", title="IPLNet: A Neural Network for Intensity-Polarization Imaging in Low Light", filename=None, landing="https://doi.org/10.1364/OL.409673", access="closed"),
    dict(id="deep_sfp2020", year=2020, group="task-network", title="Deep Shape from Polarization", filename="ba2020_deep_shape_from_polarization.pdf", url="https://arxiv.org/pdf/1903.10210"),
    dict(id="zhu2021", year=2021, group="task-network", title="Full Scene Underwater Imaging with Polarization and an Untrained Network", filename="zhu2021_full_scene_underwater.pdf", url="https://www.eee.hku.hk/optima/pub/journal/2112_OE.pdf"),
    dict(id="zhou2021", year=2021, group="task-network", title="Learning to Dehaze with Polarization", filename="zhou2021_neurips_dehaze.pdf", url="https://proceedings.neurips.cc/paper_files/paper/2021/file/5fd0b37cd7dbbb00f97ba6ce92bf5add-Paper.pdf"),
    dict(id="polar_semseg2021", year=2021, group="task-network", title="Polarization-Driven Semantic Segmentation via Efficient Attention-Bridged Fusion", filename=None, landing="https://doi.org/10.1364/OE.416130", access="open-landing-no-stable-direct-pdf-located"),
    dict(id="pgsnet2022", year=2022, group="task-network", title="Glass Segmentation Using Intensity and Spectral Polarization Cues", filename="mei2022_cvpr_pgsnet.pdf", url="https://openaccess.thecvf.com/content/CVPR2022/papers/Mei_Glass_Segmentation_Using_Intensity_and_Spectral_Polarization_Cues_CVPR_2022_paper.pdf"),
    dict(id="pgvs2023", year=2023, group="task-network", title="Multi-View Spectral Polarization Propagation for Video Glass Segmentation", filename="qiao2023_iccv_pgvs.pdf", url="https://openaccess.thecvf.com/content/ICCV2023/papers/Qiao_Multi-view_Spectral_Polarization_Propagation_for_Video_Glass_Segmentation_ICCV_2023_paper.pdf"),
    dict(id="polarized_denoising2023", year=2023, group="task-network", title="Polarized Color Image Denoising", filename="li2023_cvpr_polarized_color_denoising.pdf", url="https://openaccess.thecvf.com/content/CVPR2023/papers/Li_Polarized_Color_Image_Denoising_CVPR_2023_paper.pdf"),
    dict(id="wen2021", year=2021, group="task-network", title="Polarization Guided Specular Reflection Separation", filename="wen2021_polarization_specular_separation.pdf", url="https://arxiv.org/pdf/2103.11652"),
    dict(id="progressive2022", year=2022, group="task-network", title="Progressive Polarization Based Reflection Removal via Realistic Training Data Generation", filename=None, landing="http://hdl.handle.net/10754/675145", access="repository-landing-no-stable-pdf-located"),
    dict(id="difference_attention2022", year=2022, group="task-network", title="Polarized Reflection Removal with Difference Feature Attention Guidance", filename=None, landing="https://doi.org/10.1364/AO.471556", access="closed"),
    dict(id="rp2pn2026", year=2026, group="task-network", title="Reflection Removal Using Recurrent Polarization-to-Polarization Network", filename="bian2026_rp2pn.pdf", url="https://link.springer.com/content/pdf/10.1007/s00138-026-01837-6.pdf"),
    dict(id="dual_stream2025", year=2025, group="task-network", title="Polarized Reflection Removal with Dual-Stream Attention Guidance", filename=None, landing="https://doi.org/10.1016/j.patcog.2024.110945", access="closed"),
    dict(id="u2pnet2024", year=2024, group="task-network", title="U²PNet: An Unsupervised Underwater Image-Restoration Network Using Polarization", filename=None, landing="https://doi.org/10.1109/TCYB.2024.3365693", access="closed"),
    dict(id="polarization_line2024", year=2024, group="task-network", title="Underwater Descattering with Polarization Line Constraint", filename=None, landing="https://doi.org/10.1016/j.optlaseng.2024.108265", access="closed"),
    dict(id="upi2diff2026", year=2026, group="task-network", title="UPI²Diff: Restoring Underwater Polarization Image and Information in Turbid Conditions", filename=None, landing="https://doi.org/10.1109/TCSVT.2026.3656897", access="closed"),
    dict(id="ldpfnet2026", year=2026, group="task-network", title="LDPFNet: A Lightweight Dual-Stage Polarization Fusion Network for Underwater Image Descattering", filename=None, landing="https://doi.org/10.1364/OE.606823", access="open-landing-no-stable-direct-pdf-located"),
    dict(id="ppft2024", year=2024, group="task-network", title="Robust Depth Enhancement via Polarization Prompt Fusion Tuning", filename="ikemura2024_cvpr_ppft.pdf", url="https://openaccess.thecvf.com/content/CVPR2024/papers/Ikemura_Robust_Depth_Enhancement_via_Polarization_Prompt_Fusion_Tuning_CVPR_2024_paper.pdf"),
    dict(id="sharecmp2025", year=2025, group="task-network", title="ShareCMP: Polarization-Aware RGB-P Semantic Segmentation", filename="liu2025_sharecmp_arxiv_v3.pdf", url="https://arxiv.org/pdf/2312.03430v3"),
    dict(id="polarfree2025", year=2025, group="task-network", title="PolarFree: Polarization-Based Reflection-Free Imaging", filename="yao2025_cvpr_polarfree.pdf", url="https://openaccess.thecvf.com/content/CVPR2025/papers/Yao_PolarFree_Polarization-based_Reflection-Free_Imaging_CVPR_2025_paper.pdf"),
    dict(id="polarfree2025_supp", year=2025, group="supplement", title="PolarFree Supplemental Material", filename="yao2025_cvpr_polarfree_supplement.pdf", url="https://openaccess.thecvf.com/content/CVPR2025/supplemental/Yao_PolarFree_Polarization-based_Reflection-Free_CVPR_2025_supplemental.pdf"),
    dict(id="polaranything2025", year=2025, group="foundation", title="PolarAnything: Diffusion-Based Polarimetric Image Synthesis", filename="polaranything2025_iccv.pdf", url="https://arxiv.org/pdf/2507.17268"),
    dict(id="robustsirr2023", year=2023, group="rgb-baseline", title="Robust Single Image Reflection Removal Against Adversarial Attacks", filename="song2023_cvpr_robustsirr.pdf", url="https://openaccess.thecvf.com/content/CVPR2023/papers/Song_Robust_Single_Image_Reflection_Removal_Against_Adversarial_Attacks_CVPR_2023_paper.pdf"),

    # Foundation models and recent direct competitors.
    dict(id="dinov3", year=2025, group="foundation", title="DINOv3", filename="simeoni2025_dinov3.pdf", url="https://arxiv.org/pdf/2508.10104"),
    dict(id="dino_sfp", year=2026, group="foundation", title="Revisiting Shape from Polarization in the Era of Vision Foundation Models", filename="li2026_dinov3_shape_from_polarization.pdf", url="https://arxiv.org/pdf/2603.04817v1"),
    dict(id="general_restoration", year=2026, group="foundation", title="Learning Polarization Image Restoration with General Restoration Priors", filename="li2026_general_restoration_priors.pdf", url="https://arxiv.org/pdf/2609.30728v1"),
    dict(id="windowseat", year=2026, group="foundation", title="Reflection Removal Through Efficient Adaptation of Diffusion Transformers", filename="zakarin2026_windowseat.pdf", url="https://arxiv.org/pdf/2512.05000v1"),
    dict(id="doris", year=2026, group="foundation", title="DORIS: Polarization Aware Multimodal Degradation Perception for Underwater Image Restoration", filename="zhang2026_doris_v2.pdf", url="https://arxiv.org/pdf/2610.17991v2"),
    dict(id="polarvlm", year=2026, group="foundation", title="PolarVLM", filename="polarvlm2026.pdf", url="https://arxiv.org/pdf/2605.07574v1"),
    dict(id="segrgbx", year=2026, group="foundation", title="SegRGB-X: General RGB-X Semantic Segmentation Model", filename="segrgbx2026.pdf", url="https://arxiv.org/pdf/2603.28023v1"),
    dict(id="foundir_v2", year=2026, group="foundation", title="FoundIR-v2", filename="foundir_v2_2026.pdf", url="https://arxiv.org/pdf/2512.09282"),
    dict(id="nafnet", year=2022, group="foundation", title="Simple Baselines for Image Restoration (NAFNet)", filename="chen2022_nafnet.pdf", url="https://arxiv.org/pdf/2204.04676"),
    dict(id="instructir", year=2024, group="foundation", title="InstructIR: High-Quality Image Restoration Following Human Instructions", filename="conde2024_instructir.pdf", url="https://arxiv.org/pdf/2401.16468"),
    dict(id="segformer", year=2021, group="foundation", title="SegFormer", filename="xie2021_segformer.pdf", url="https://arxiv.org/pdf/2105.15203"),
    dict(id="dinov2", year=2023, group="foundation", title="DINOv2: Learning Robust Visual Features without Supervision", filename="oquab2023_dinov2.pdf", url="https://arxiv.org/pdf/2304.07193"),
    dict(id="pbp_sam", year=2026, group="foundation", title="PBP-SAM", filename=None, landing="https://doi.org/10.1364/AO.607332", access="abstract-only"),

    # Reports, manuals, and locally supplied material.
    dict(id="ppft_supp", year=2024, group="supplement", title="PPFT Supplemental Material", filename="ikemura2024_ppft_supplement.pdf", url="https://openaccess.thecvf.com/content/CVPR2024/supplemental/Ikemura_Robust_Depth_Enhancement_CVPR_2024_supplemental.pdf"),
    dict(id="lin_thesis", year=2026, group="thesis", title="基于偏振成像的水下图像去散射技术研究", filename="lin2026_underwater_polarization_thesis.pdf", local=str(ROOT / "lin2026_underwater_polarization_thesis.pdf")),
    dict(id="lucid_manual", year=2024, group="manufacturer", title="LUCID PHX050S Polarized Technical Reference 1.72.0.0", filename="lucid_phx050s_polarized_1.72.0.0.zip", local="/mnt/ssd/polycamera_offline/cache/PHX050S-Polarized_1.72.0.0_Documentation_English.zip", kind="zip"),
    dict(id="sony_polarsens", year=2021, group="manufacturer", title="Sony Polarization Image Sensor Product Information", filename=None, landing="https://www.sony-semicon.com/en/products/is/industry.html", access="product-page-no-stable-pdf-located"),
    dict(id="opening_report", year=2026, group="project-report", title="紧凑可控照明偏振三维开题报告v1", filename="polycamera_compact_3d_opening_report_v1.pdf", local=str(PRE_UNIT / "紧凑偏振三维开题报告-v1.pdf")),
    dict(id="umpd2026", year=2026, group="dataset", title="UMPD: An Underwater Multi-Scene Polarization Dataset Acquired under Active Illumination for Image Restoration", filename=None, landing="https://doi.org/10.57760/sciencedb.019z3", access="dataset-open-cc-by-4.0"),

    # Target literature for the refocused compact polarimetric 3D proposal.
    dict(id="geng2011_structured_light", year=2011, group="3d-system", title="Structured-Light 3D Surface Imaging: A Tutorial", filename="geng2011_structured_light_tutorial.pdf", url="https://pro.univ-lille.fr/fileadmin/user_upload/pages_pros/esben_andresen/Geng_-_Structured-light_3D_surface_imaging.pdf"),
    dict(id="zhang2018_structured_light", year=2018, group="3d-system", title="High-Speed 3D Shape Measurement with Structured Light Methods: A Review", filename="zhang2018_high_speed_structured_light_review.pdf", url="https://engineering.purdue.edu/ZhangLab/publications/papers/2018-ole-realtime.pdf"),
    dict(id="queau2018_led_ps", year=2018, group="controlled-light", title="LED-Based Photometric Stereo: Modeling, Calibration and Numerical Solution", filename="queau2018_led_photometric_stereo.pdf", url="https://arxiv.org/pdf/1707.01018"),
    dict(id="normal_integration_survey2018", year=2018, group="geometry", title="Normal Integration: A Survey", filename="queau2018_normal_integration_survey.pdf", url="https://cvai.cit.tum.de/_media/spezial/bib/jmiv_integration_1.pdf"),
    dict(id="dofp_nonuniform2020", year=2020, group="measurement", title="Reconstructing Stokes Parameters from Non-Uniform Division-of-Focal-Plane Modulation", filename="jiang2020_nonuniform_dofp_stokes.pdf", url="https://arxiv.org/pdf/2003.12275"),
    dict(id="polar_brdf2020", year=2020, group="polar-geometry", title="Accurate Polarimetric BRDF for Real Polarization Scene Rendering", filename="kondo2020_polarimetric_brdf.pdf", url="https://www.ecva.net/papers/eccv_2020/papers_ECCV/papers/123640222.pdf"),
    dict(id="deep_polar_3d2021", year=2021, group="polar-geometry", title="Deep Polarization Imaging for 3D Shape and SVBRDF Acquisition", filename="deschaintre2021_deep_polarization_3d.pdf", url="https://openaccess.thecvf.com/content/CVPR2021/papers/Deschaintre_Deep_Polarization_Imaging_for_3D_Shape_and_SVBRDF_Acquisition_CVPR_2021_paper.pdf"),
    dict(id="dofp_temporal_spatial2021", year=2021, group="measurement", title="Temporal and Spatial Error Model for Estimating the Measurement Precision of Division-of-Focal-Plane Polarimeters", filename=None, landing="https://doi.org/10.1364/OE.428202", access="open-landing-no-stable-direct-pdf-located"),
    dict(id="dofp_noise2022", year=2022, group="measurement", title="Noise Analysis in Stokes Parameter Reconstruction for Division-of-Focal-Plane Polarimeters", filename=None, landing="https://doi.org/10.1364/AO.462059", access="open-landing-no-stable-direct-pdf-located"),
    dict(id="spw2022", year=2022, group="polar-geometry", title="Shape from Polarization for Complex Scenes in the Wild", filename="lei2022_cvpr_spw.pdf", url="https://openaccess.thecvf.com/content/CVPR2022/papers/Lei_Shape_From_Polarization_for_Complex_Scenes_in_the_Wild_CVPR_2022_paper.pdf"),
    dict(id="polar_ps2022", year=2022, group="controlled-light", title="Polar-Photometric Stereo Under Natural Illumination", filename="ding2022_polar_photometric_stereo.pdf", url="https://polarps.github.io/static/file/polarps.pdf"),
    dict(id="bini2022", year=2022, group="geometry", title="Bilateral Normal Integration", filename="cao2022_bilateral_normal_integration.pdf", url="https://www.ecva.net/papers/eccv_2022/papers_ECCV/papers/136610545.pdf"),
    dict(id="uncertainty_mvps2022", year=2022, group="geometry", title="Uncertainty-Aware Deep Multi-View Photometric Stereo", filename="kaya2022_uncertainty_aware_mvps.pdf", url="https://openaccess.thecvf.com/content/CVPR2022/papers/Kaya_Uncertainty-Aware_Deep_Multi-View_Photometric_Stereo_CVPR_2022_paper.pdf"),
    dict(id="releaps2023", year=2023, group="controlled-light", title="ReLeaPS: Reinforcement Learning-Based Illumination Planning for Generalized Photometric Stereo", filename="chan2023_iccv_releaps.pdf", url="https://openaccess.thecvf.com/content/ICCV2023/papers/Chan_ReLeaPS__Reinforcement_Learning-based_Illumination_Planning_for_Generalized_Photometric_Stereo_ICCV_2023_paper.pdf"),
    dict(id="metric3dv2_2024", year=2024, group="rgb-geometry", title="Metric3D v2: A Versatile Monocular Geometric Foundation Model for Zero-Shot Metric Depth and Surface Normal Estimation", filename="hu2024_metric3dv2.pdf", url="https://arxiv.org/pdf/2404.15506"),
    dict(id="dsine2024", year=2024, group="rgb-geometry", title="Rethinking Inductive Biases for Surface Normal Estimation", filename="bae2024_cvpr_dsine.pdf", url="https://openaccess.thecvf.com/content/CVPR2024/papers/Bae_Rethinking_Inductive_Biases_for_Surface_Normal_Estimation_CVPR_2024_paper.pdf"),
    dict(id="depth_anything_v2_2024", year=2024, group="rgb-geometry", title="Depth Anything V2", filename="yang2024_depth_anything_v2.pdf", url="https://arxiv.org/pdf/2406.09414"),
    dict(id="aux_edges2024", year=2024, group="geometry", title="Discontinuity-Preserving Normal Integration with Auxiliary Edges", filename="kim2024_cvpr_auxiliary_edges.pdf", url="https://openaccess.thecvf.com/content/CVPR2024/papers/Kim_Discontinuity-preserving_Normal_Integration_with_Auxiliary_Edges_CVPR_2024_paper.pdf"),
    dict(id="mtlora2024", year=2024, group="transfer", title="MTLoRA: Low-Rank Adaptation Approach for Efficient Multi-Task Learning", filename="agiza2024_cvpr_mtlora.pdf", url="https://openaccess.thecvf.com/content/CVPR2024/papers/Agiza_MTLoRA_Low-Rank_Adaptation_Approach_for_Efficient_Multi-Task_Learning_CVPR_2024_paper.pdf"),
    dict(id="lipids2025", year=2025, group="controlled-light", title="LIPIDS: Learning-Based Illumination Planning in Discretized Light Space for Photometric Stereo", filename="tiwari2025_wacv_lipids.pdf", url="https://www.openaccess.thecvf.com/content/WACV2025/papers/Tiwari_LIPIDS_Learning-Based_Illumination_Planning_in_Discretized_Light_Space_for_Photometric_WACV_2025_paper.pdf"),
    dict(id="moge2025", year=2025, group="rgb-geometry", title="MoGe: Unlocking Accurate Monocular Geometry Estimation for Open-Domain Images with Optimal Training Supervision", filename="wang2025_cvpr_moge.pdf", url="https://openaccess.thecvf.com/content/CVPR2025/papers/Wang_MoGe_Unlocking_Accurate_Monocular_Geometry_Estimation_for_Open-Domain_Images_with_CVPR_2025_paper.pdf"),
    dict(id="generic_normal_integration2025", year=2025, group="geometry", title="Discontinuity-Aware Normal Integration for Generic Central Camera Models", filename="milano2025_iccv_generic_normal_integration.pdf", url="https://openaccess.thecvf.com/content/ICCV2025/papers/Milano_Discontinuity-aware_Normal_Integration_for_Generic_Central_Camera_Models_ICCV_2025_paper.pdf"),
    dict(id="moge2_2025", year=2025, group="rgb-geometry", title="MoGe-2: Accurate Monocular Geometry with Metric Scale and Sharp Details", filename="wang2025_neurips_moge2.pdf", url="https://proceedings.neurips.cc/paper_files/paper/2025/file/336572db3e99930814d6b328d4220cb6-Paper-Conference.pdf"),
    dict(id="stablenormal2024", year=2024, group="rgb-geometry", title="StableNormal: Reducing Diffusion Variance for Stable and Sharp Normal", filename="ye2024_stablenormal.pdf", url="https://arxiv.org/pdf/2406.16864"),
    dict(id="sfpuel2024", year=2024, group="polar-geometry", title="SfPUEL: Shape from Polarization under Unknown Environment Light", filename="lyu2024_neurips_sfpuel.pdf", url="https://proceedings.neurips.cc/paper_files/paper/2024/file/b0313c2f4501a81d0e0d4a1e8fbf4995-Paper-Conference.pdf"),
    dict(id="poppy2026", year=2026, group="polar-geometry", title="Poppy: Polarization-Based Plug-and-Play Guidance for Enhancing Monocular Normal Estimation", filename="kim2026_eccv_poppy.pdf", url="https://arxiv.org/pdf/2603.27891"),
    dict(id="deep_polar_sss2024", year=2024, group="polar-geometry", title="Deep Polarization Cues for Single-Shot Shape and Subsurface Scattering Estimation", filename="li2024_eccv_deep_polarization_sss.pdf", url="https://www.ecva.net/papers/eccv_2024/papers_ECCV/papers/08385.pdf"),
    dict(id="polarized3d2015", year=2015, group="polar-geometry", title="Polarized 3D: High-Quality Depth Sensing with Polarization Cues", filename="kadambi2015_iccv_polarized3d.pdf", url="https://openaccess.thecvf.com/content_iccv_2015/papers/Kadambi_Polarized_3D_High-Quality_ICCV_2015_paper.pdf"),
    dict(id="coarse_depth_polar3d2024", year=2024, group="polar-geometry", title="High-Precision Polarization Imaging for Three-Dimensional Reconstruction Aided by a Separate Coarse Depth Map", filename=None, landing="https://doi.org/10.1364/AO.517452", access="open-fulltext-browser-pdf-download-blocked"),
    dict(id="dofp_calibration2013", year=2013, group="measurement", title="Calibration Methods for Division-of-Focal-Plane Polarimeters", filename=None, landing="https://doi.org/10.1364/OE.21.021039", access="open-fulltext-browser-pdf-download-blocked"),
    dict(id="color_dofp_demosaic2021", year=2021, group="measurement", title="Linear Polarization Demosaicking for Monochrome and Colour Polarization Focal Plane Arrays", filename="qiu2021_color_polarization_demosaicking.pdf", url="https://vccimaging.org/Publications/Simeng2021Demosaic/Simeng2021Demosaic.pdf"),
    dict(id="vdi2634_part2_2012", year=2012, group="metrology-standard", title="VDI/VDE 2634 Part 2: Optical 3-D Measuring Systems—Optical Systems Based on Area Scanning", filename=None, landing="https://www.dinmedia.de/en/technical-rule/vdi-vde-2634-blatt-2/154896837", access="withdrawn-standard-replaced-by-iso-10360-13"),
    dict(id="iso10360_13_2021", year=2021, group="metrology-standard", title="ISO 10360-13:2021—Acceptance and Reverification Tests for Optical 3D Coordinate Measuring Systems", filename=None, landing="https://www.iso.org/standard/74957.html", access="official-standard-metadata"),
    dict(id="icasio2024_structured_light_metrology", year=2024, group="3d-system", title="VDI/VDE 2634-2 and ISO 10360-13 Performance Evaluation Tests, and Systematic Errors in Structured Light Systems", filename=None, landing="https://www.nist.gov/publications/vdivde-2634-2-and-iso-10360-13-performance-evaluation-tests-and-systematic-errors", access="official-landing-fulltext-link"),
    dict(id="gradnorm2018", year=2018, group="transfer", title="GradNorm: Gradient Normalization for Adaptive Loss Balancing in Deep Multitask Networks", filename="chen2018_gradnorm.pdf", url="https://proceedings.mlr.press/v80/chen18a/chen18a.pdf"),
    dict(id="pcgrad2020", year=2020, group="transfer", title="Gradient Surgery for Multi-Task Learning", filename="yu2020_neurips_pcgrad.pdf", url="https://proceedings.neurips.cc/paper/2020/file/3fe78a8acf5fda99de95303940a2420c-Paper.pdf"),
    dict(id="cagrad2021", year=2021, group="transfer", title="Conflict-Averse Gradient Descent for Multi-Task Learning", filename="liu2021_cagrad.pdf", url="https://arxiv.org/pdf/2110.14048"),
]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def portable_path(path: Path) -> str:
    resolved = path.resolve()
    return resolved.relative_to(REPO_ROOT).as_posix() if resolved.is_relative_to(REPO_ROOT) else str(resolved)


def valid_file(path: Path, kind: str) -> bool:
    if not path.exists() or path.stat().st_size < 1024:
        return False
    prefix = path.read_bytes()[:8]
    return prefix.startswith(b"PK") if kind == "zip" else prefix.startswith(b"%PDF")


def pdf_pages(path: Path) -> int | None:
    try:
        output = subprocess.check_output(["pdfinfo", str(path)], text=True, stderr=subprocess.DEVNULL)
        for line in output.splitlines():
            if line.startswith("Pages:"):
                return int(line.split(":", 1)[1].strip())
    except Exception:
        pass
    return None


def fetch(url: str, destination: Path, kind: str) -> None:
    temporary = destination.with_suffix(destination.suffix + ".part")
    for attempt in range(3):
        try:
            request = Request(url, headers={"User-Agent": "Mozilla/5.0 PolyCamera academic reference audit"})
            with urlopen(request, timeout=120) as response, temporary.open("wb") as output:
                shutil.copyfileobj(response, output)
            if not valid_file(temporary, kind):
                raise RuntimeError("download did not contain the expected PDF/ZIP magic")
            temporary.replace(destination)
            return
        except Exception:
            temporary.unlink(missing_ok=True)
            if attempt == 2:
                raise
            time.sleep(2**attempt)


def main() -> None:
    ROOT.mkdir(parents=True, exist_ok=True)
    rows = []
    for source in SOURCES:
        row = dict(source)
        if source.get("local"):
            row["local"] = portable_path(Path(source["local"]))
        filename = source.get("filename")
        if not filename:
            row["status"] = source.get("access", "metadata-only")
            rows.append(row)
            print(f"metadata {source['id']}: {row['status']}")
            continue
        destination = ROOT / filename
        kind = source.get("kind", "pdf")
        try:
            local = Path(source["local"]) if source.get("local") else None
            if local is not None:
                same_file = local.resolve() == destination.resolve()
                if same_file:
                    if not valid_file(destination, kind):
                        raise FileNotFoundError(f"archived local source is unavailable: {local}")
                else:
                    if not valid_file(local, kind):
                        raise RuntimeError(f"local source failed validation: {local}")
                    if not valid_file(destination, kind) or sha256(local) != sha256(destination):
                        destination.unlink(missing_ok=True)
                        shutil.copy2(local, destination)
            elif not valid_file(destination, kind):
                destination.unlink(missing_ok=True)
                fetch(source["url"], destination, kind)
            if not valid_file(destination, kind):
                raise RuntimeError("copied/downloaded artifact failed validation")
            row.update(
                status="downloaded" if source.get("url") else "copied-local",
                path=str(destination),
                bytes=destination.stat().st_size,
                sha256=sha256(destination),
            )
            if kind == "pdf":
                row["pages"] = pdf_pages(destination)
            print(f"ok {source['id']}: {destination.name}")
        except Exception as error:
            row.update(status="failed", error=f"{type(error).__name__}: {error}")
            print(f"FAILED {source['id']}: {row['error']}")
        rows.append(row)

    summary = {
        "library_root": str(ROOT),
        "claim_boundary": "Only official, author-hosted, repository, arXiv, or locally supplied files are downloaded. Closed or abstract-only sources remain metadata-only; no unofficial paywall bypass is used.",
        "counts": {
            state: sum(row["status"] == state for row in rows)
            for state in sorted({row["status"] for row in rows})
        },
        "sources": rows,
    }
    MANIFEST.write_text(json.dumps(summary, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(summary["counts"], ensure_ascii=False, sort_keys=True))
    print(f"wrote {MANIFEST}")


if __name__ == "__main__":
    main()
