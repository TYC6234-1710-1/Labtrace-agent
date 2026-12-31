from dataclasses import dataclass


@dataclass(frozen=True)
class Profile:
    name: str
    questions: tuple[str, ...]
    entities: tuple[str, ...]
    relations: tuple[str, ...]
    report_title: str
    sections: tuple[str, ...] = ("已完成", "阻塞", "下一步", "待确认")


PROFILES = {
    "research": Profile(
        "科研项目", ("上次为什么更换评估指标？", "哪些实验需要重跑？"),
        ("实验", "指标", "数据集", "决策", "任务", "负责人", "阻塞", "进展"),
        ("负责", "依赖", "使用", "原因", "状态", "截止", "替代", "涉及"), "组会简报",
    ),
    "general": Profile(
        "通用项目", ("上线前还卡在哪一步？", "谁负责发布检查？"),
        ("会议", "任务", "负责人", "截止时间", "阻塞", "决策", "进展"),
        ("负责", "依赖", "原因", "状态", "截止", "替代", "涉及"), "项目周报",
    ),
}
