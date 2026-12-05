"""Local, deterministic prose provider for development without external API calls."""
from __future__ import annotations

from typing import Any


def generate_prose(configuration_data: dict[str, Any], user_requirements: str = "") -> dict[str, Any]:
    brief = configuration_data.get("structured_brief") or configuration_data
    target = int(brief.get("target_length", 1500))
    genre = str(brief.get("genre") or "奇幻")
    category = str(brief.get("display_name") or brief.get("original_category") or "冒险")
    tags = brief.get("original_tags") or []
    tag_note = "、".join(str(item) for item in tags[:5])
    prompt = str(user_requirements or brief.get("user_requirements") or "")
    seed = (
        f"《雾门之后》\n\n沈砚在旧城的钟声里发现了一扇从未存在过的门。门后并非传说中的宝库，"
        f"而是一座被暴雨围困的边城。作为一名{genre}世界里的年轻守灯人，他原本只想找到失踪的师父，"
        f"却在城门即将关闭时遇见了带着破损地图的巡夜人。\n\n"
        f"他们沿着地图上褪色的标记追查，逐渐发现每一盏熄灭的灯都对应着城中一段被人抹去的记忆。"
        f"沈砚掌握的微弱火种只能照亮片刻，却足以让躲藏在雾中的影子显形。巡夜人不肯说明地图的来历，"
        f"两人因此数次分道扬镳，又在危急关头被同一个谜团拉回一起。\n\n"
        f"为打开北塔，他们必须在天亮前集齐三枚铜钥匙。沈砚没有选择正面冲入守卫森严的塔门，"
        f"而是利用灯火映出的旧墙刻痕找到一条废弃水道。途中，巡夜人终于承认她曾参与封锁边城，"
        f"但当年的决定是为了阻止更大的灾祸。沈砚没有立刻原谅她，只把最后一枚钥匙交到她手中："
        f"“真相由我们一起看完，再决定谁该承担后果。”\n\n"
        f"北塔顶端的雾核正在吞没整座城。两人把三枚钥匙插入石盘，灯火沿着裂缝一路升起。"
        f"雾散去时，沈砚看见师父留下的信：那扇门并不是逃离边城的出口，而是让被抹去的人重新被记起的入口。"
        f"天亮后，他没有离开，而是与巡夜人一起修复城里的灯。新的旅程从第一盏灯重新亮起时开始。"
    )
    if tag_note:
        seed += f"\n\n本次创作参考的原始标签：{tag_note}。"
    if prompt:
        seed += f"\n\n创作者补充要求：{prompt}"
    # Local mock copy is visibly identified by its provider/model metadata. Keep
    # it long enough for the existing Generate UI to exercise target-length states.
    continuations = [
        "\n\n雾退之后，沈砚在北塔地基找到一枚刻着师父名字的铜片。它没有答案，只指向城外更远的山脉。巡夜人把地图摊在桌上，两人决定先修好沿途的灯，再追查失踪者留下的线索。",
        "\n\n接下来的日子里，沈砚学会用灯火辨认雾的流向。每次点亮一盏旧灯，他都会听见一段被遗忘的往事。那些声音并没有替他做出选择，却让他明白，守住一座城需要有人愿意记住其中每一个普通的人。",
        "\n\n巡夜人也开始把当年封城的记录交给居民审阅。有人愤怒，有人沉默，也有人愿意帮忙重建。沈砚没有替任何人宣布原谅，只陪着他们把破损的城门一块块修好。事情并未因此变得轻松，但每个人终于可以亲自面对真相。",
        "\n\n春雨落下时，城外的雾门再次显现。门后传来熟悉的钟声，沈砚把师父的铜片收进衣袋，带上新修好的提灯。巡夜人问他是否害怕，他点头承认，却仍迈出了第一步。灯光照不到所有答案，但足以照亮眼前的路。",
    ]
    text = seed
    cursor = 0
    while sum(not c.isspace() for c in text) < max(180, int(target * 0.65)):
        text += continuations[cursor % len(continuations)]
        cursor += 1
    return {"text": text, "model": "mock-local", "usage": {"source": "mock"},
            "elapsed_ms": 0, "character_count": len("".join(text.split())),
            "target_length": target, "length_status": "mock"}
