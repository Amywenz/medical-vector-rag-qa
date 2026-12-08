"""Split compound questions and keep their shared topic."""
import re

INTENTS = {
    "挂号科室": r"(?:挂|看|就诊于)(?:哪个|哪一?个?|什么)(?:科室|科)|(?:去)?哪个科(?:就诊)?",
    "用药": r"(?:吃|服用|用)(?:什么|哪种|哪些|啥)药|(?:怎么|如何)用药|有什么药(?:可以|能)吃",
    "检查": r"(?:做|查)(?:什么|哪种|哪些)检查|(?:怎么|如何)确诊",
    "症状": r"(?:有|会有)(?:什么|哪些)症状|有什么表现",
    "预防": r"(?:怎么|如何)预防",
    "原因": r"(?:是什么|有什么|什么)(?:原因|引起的)|怎么回事|为什么",
    "治疗": r"(?:怎么|如何|怎样)(?:治疗|治|处理|缓解)|怎么办|咋办|多久能好|要治疗多久",
    "药品信息": r"有什么(?:副作用|作用|功效|用途)|(?:作用|功效|用途|适应症)是什么",
}
INTENT = re.compile("|".join(f"(?P<i{i}>{pattern})" for i, pattern in enumerate(INTENTS.values())))
LEAD = re.compile(r"^(?:还想问|另外|以及|还有|同时|并且|还|也|请问|又)*\s*")
CONNECTOR = rf"(?:以及|并且|还有|另外|和|还)(?=(?:要|需要|该|应该)?(?:{'|'.join(INTENTS.values())}))"
MODAL = re.compile(r"(?:要|需要|该|应该|可以|能|的|了)+$")


def question_intent(question: str) -> str:
    match = INTENT.search(question)
    return tuple(INTENTS)[int(match.lastgroup[1:])] if match else ""


def topic_of(question: str) -> str:
    match = INTENT.search(question)
    if not match:
        return ""
    return MODAL.sub("", LEAD.sub("", question[:match.start()])).strip()


def split_questions(question: str) -> list[tuple[str, str]]:
    # Commas also delimit descriptions and symptom lists. A soft boundary
    # only splits if the text on both sides carries its own question intent.
    parts = []
    shared_topic = ""
    for sentence in re.split(r"[？?。；;！!\n]+", question):
        current = ""
        for raw in re.split(r"[,，、]|" + CONNECTOR, sentence):
            raw = raw.strip()
            if not raw:
                continue
            if question_intent(current) and question_intent(raw):
                part = current
                topic = topic_of(part)
                shared_topic = topic or shared_topic
                parts.append((part if topic else shared_topic + LEAD.sub("", part), question_intent(part)))
                current = raw
            else:
                current = f"{current}，{raw}" if current else raw
        if current:
            topic = topic_of(current)
            shared_topic = topic or shared_topic
            part = current if topic or not question_intent(current) else shared_topic + LEAD.sub("", current)
            parts.append((part, question_intent(current)))
    return parts
