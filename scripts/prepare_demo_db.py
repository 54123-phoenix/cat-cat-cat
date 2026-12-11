"""Build an isolated competition showcase SQLite database without touching cat-backend/data/cat_community.db.

Preserves all 94 imported cat identities (id, reference_id, name), all original
92 cat_images, and reference_catalog metadata. Adds 11 real multi-angle photos
only to the isolated database; rebuild its separate reference snapshot afterward.
"""
from __future__ import annotations

import json
import argparse
import hashlib
import os
import shutil
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPT_ROOT = Path(__file__).resolve().parent.parent
REPO = SCRIPT_ROOT if (SCRIPT_ROOT / "cat-backend").is_dir() else SCRIPT_ROOT / "cat-cat-cat"
BACKEND = REPO / "cat-backend"
SOURCE_DB = BACKEND / "data" / "cat_community.db"
OUT_DIR = REPO.parent / "demo-showcase"
DEMO_DB = OUT_DIR / "demo_cat_community.db"
DEMO_UPLOADS = OUT_DIR / "demo-uploads"
ARCHIVE_IMAGES = REPO / "artifacts" / "campus" / "source-audit" / "archive-images" / "uploads" / "cats"
DEMO_PASSWORD = ""
REVIEW_PASSWORD = ""
GALLERY_FILES = {
    46: [
        "464c7c6e_148826_5.jpg", "55b27a13_148826_1.jpg",
        "30963d42_148826_2.jpg", "065f234e_108968_1.jpg",
        "3988143e_108968_3.jpg", "24b318ac_108968_5.jpg",
    ],
    12: [
        "196d57ef_56049_7.jpg", "54343074_56048_1.jpg",
        "2b74a0cf_56049_3.jpg", "07dbb744_56048_5.jpg",
        "30dd50aa_56048_6.jpg",
    ],
}
COMMUNITY_FILES = ["31fac290_108968_2.jpg", "4581d96c_108968_0.jpg"]
HELD_OUT_QUERY = "1ebd1de9_148826_6.jpg"


def gallery_url(filename: str) -> str:
    return f"/uploads/cats/demo_gallery/{filename}"


def prepare_demo_assets() -> None:
    """Copy all production assets, then create independent, corrected 1600px JPEGs."""
    from PIL import Image, ImageOps

    source_uploads = BACKEND / "uploads"
    shutil.copytree(source_uploads, DEMO_UPLOADS, dirs_exist_ok=True, copy_function=shutil.copy2)
    gallery = DEMO_UPLOADS / "cats" / "demo_gallery"
    gallery.mkdir(parents=True, exist_ok=True)
    manifest = {"copied_originals": [], "gallery": [], "held_out_query": str(ARCHIVE_IMAGES / HELD_OUT_QUERY)}
    for source in sorted(source_uploads.rglob("*")):
        if not source.is_file():
            continue
        target = DEMO_UPLOADS / source.relative_to(source_uploads)
        assert not source.samefile(target), "Demo resources must be copies, never hard links"
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        assert hashlib.sha256(target.read_bytes()).hexdigest() == digest
        manifest["copied_originals"].append({"path": str(source.relative_to(source_uploads)), "sha256": digest})
    for filename in [*GALLERY_FILES[46], *GALLERY_FILES[12], *COMMUNITY_FILES]:
        source = ARCHIVE_IMAGES / filename
        with Image.open(source) as original:
            image = ImageOps.exif_transpose(original).convert("RGB")
            source_size = image.size
            image.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
            target = gallery / filename
            image.save(target, "JPEG", quality=95, subsampling=0, optimize=True)
            manifest["gallery"].append({
                "file": filename, "source_size": source_size, "output_size": image.size,
                "cat_id": 46 if filename in GALLERY_FILES[46] + COMMUNITY_FILES else 12,
                "reference": filename not in COMMUNITY_FILES,
                "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
            })
    assert HELD_OUT_QUERY not in [*GALLERY_FILES[46], *GALLERY_FILES[12], *COMMUNITY_FILES]
    (OUT_DIR / "demo-assets-manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Independent original copies: {len(manifest['copied_originals'])}; prepared gallery/community images: {len(manifest['gallery'])}")

from passlib.context import CryptContext

_pwd_ctx = CryptContext(schemes=["bcrypt"], deprecated="auto")


def get_password_hash(password: str) -> str:
    return _pwd_ctx.hash(password)


def main() -> None:
    if not DEMO_PASSWORD or not REVIEW_PASSWORD:
        raise ValueError("Set DEMO_PASSWORD and REVIEW_PASSWORD or pass both explicit password options")
    if SOURCE_DB.resolve() == DEMO_DB.resolve():
        raise ValueError("Source and output database must be different files")
    if not SOURCE_DB.is_file():
        raise FileNotFoundError(f"Source database not found: {SOURCE_DB}")
    expected_paths = {gallery_url(name) for names in GALLERY_FILES.values() for name in names}
    src = sqlite3.connect(f"file:{SOURCE_DB.as_posix()}?mode=ro", uri=True)
    existing_paths = {row[0] for row in src.execute("SELECT image_path FROM cat_images")}
    existing_demo_users = {row[0] for row in src.execute("SELECT username FROM users WHERE username IN ('demo','reviewer','aming','ningning')")}
    already_enriched = expected_paths.issubset(existing_paths) and len(existing_demo_users) == 4
    if (expected_paths & existing_paths or existing_demo_users) and not already_enriched:
        src.close()
        raise ValueError("Source is partially enriched. Use --source-db with the untouched backup to avoid duplicate seed data")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if DEMO_DB.exists():
        DEMO_DB.unlink()

    # Consistent copy from the untouched source DB
    dst = sqlite3.connect(DEMO_DB)
    src.backup(dst)
    src.close()

    if already_enriched:
        # A rerun against the synchronized local database copies its existing
        # enrichment instead of duplicating photos, interactions, or records.
        for cid, photo_count in ((46, 7), (12, 6)):
            assert dst.execute("SELECT COUNT(*) FROM cat_images WHERE cat_id=?", (cid,)).fetchone()[0] == photo_count
        for cid in (46, 8):
            assert dst.execute("SELECT COUNT(*) FROM health_records WHERE cat_id=?", (cid,)).fetchone()[0] == 3
            assert dst.execute("SELECT COUNT(*) FROM sightings WHERE cat_id=? AND status='approved'", (cid,)).fetchone()[0] >= 5
        for username, password in (("demo", DEMO_PASSWORD), ("reviewer", REVIEW_PASSWORD)):
            dst.execute("UPDATE users SET password_hash=? WHERE username=?", (get_password_hash(password), username))
        assert not dst.execute("PRAGMA foreign_key_check").fetchall()
        dst.commit()
        assert dst.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        dst.close()
        print("Source already enriched; copied without duplicate data:", DEMO_DB)
        return

    # Keep the local recognition identity map byte-for-byte equivalent as rows.
    protected_rows = {
        "identities": dst.execute("SELECT id, reference_id, name FROM cats ORDER BY id").fetchall(),
        "cat_images": dst.execute("SELECT * FROM cat_images ORDER BY id").fetchall(),
        "reference_catalog": dst.execute("SELECT * FROM reference_catalog ORDER BY id").fetchall(),
    }

    dst.execute("PRAGMA foreign_keys = ON")
    now = datetime.now(timezone.utc).replace(tzinfo=None)

    def ts_ago(days: int = 0, hours: int = 0, minutes: int = 0) -> str:
        dt = now - timedelta(days=days, hours=hours, minutes=minutes)
        return dt.replace(second=0, microsecond=0).strftime("%Y-%m-%d %H:%M:%S")

    def campus_ts(days: int, hour: int, minute: int) -> str:
        """A past campus wall-clock time, stored in the backend's UTC convention."""
        campus_now = now + timedelta(hours=8)
        local_dt = (campus_now - timedelta(days=days)).replace(
            hour=hour, minute=minute, second=0, microsecond=0
        )
        utc_dt = local_dt - timedelta(hours=8)
        assert utc_dt < now, "Showcase observations must be in the past"
        return utc_dt.strftime("%Y-%m-%d %H:%M:%S")

    # 1. Seed showcase accounts (admin stays untouched)
    users = [
        ("demo", get_password_hash(DEMO_PASSWORD), "复旦猫友小羽", "user", None, 420, 5, 6),
        ("reviewer", get_password_hash(REVIEW_PASSWORD), "猫协审核员林栖", "reviewer", None, 860, 8, 12),
        ("aming", get_password_hash(DEMO_PASSWORD), "光草摄影师阿明", "user", None, 640, 6, 9),
        ("ningning", get_password_hash(DEMO_PASSWORD), "南区铲屎官宁宁", "user", None, 510, 5, 7),
    ]
    # Demo-only classmates give the featured post real, auditable like rows.
    # No production accounts or social interactions are changed.
    classmates = ["小禾", "沐沐", "书屿", "阿柚", "一诺", "小满", "知秋", "安安", "听澜", "小麦", "晴川", "晚舟"]
    for index, nickname in enumerate(classmates, start=1):
        users.append((f"demo_classmate_{index:02d}", users[0][1], f"复旦猫友{nickname}", "user", None, 120, 2, 2))
    user_ids: dict[str, int] = {}
    for username, pwd_hash, nickname, role, avatar, xp, level, streak in users:
        cur = dst.execute(
            """
            INSERT INTO users (username, password_hash, nickname, role, avatar, created_at, xp, level, longest_streak, token_version, campus_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 1)
            """,
            (username, pwd_hash, nickname, role, avatar, ts_ago(days=30, hours=4), xp, level, streak),
        )
        user_ids[username] = int(cur.lastrowid)

    admin_id = dst.execute("SELECT id FROM users WHERE username = 'admin'").fetchone()[0]

    # 2. Curated hero cats — visually verified real campus photos
    #    with zero white margins, diverse coat colors, and exact order via created_at DESC.
    #    NEVER alter identities, existing cat_images, or reference_catalog!
    hero_cats = [
        # (cat_id, hours_ago, nickname, gender, neutered, age_estimate, color, personality, story, location, radar, quote)
        (
            46, 0, "北区饺子", "公", "已绝育", "约3岁", "橘白",
            "亲人、爱贴贴、北区巡逻员",
            "饺子常在北区学生公寓前的石砖步道与草坪猫窝附近晒太阳。熟悉的同学轻轻摸头时，它会眯起眼睛，像在笑。猫协定期补水、照护；请科学投喂，不喂高盐食物，也让它随时自在离开。",
            "北区宿舍", [5, 3, 1, 5, 4], "在北区的步道上，慢慢认识、轻轻打招呼，今天也有温柔的小相遇。",
        ),
        (
            8, 1, "金橘学长", "公", "已绝育", "约3岁", "纯橘",
            "沉稳、大气、亲人、爱晒太阳",
            "段誉常驻图书馆门口的阳光窗台，午后陪自习的同学晒太阳，傍晚慢悠悠踱到草坪边。沉稳亲人的金橘学长有猫协定期照护；路过时轻声招呼、保持温柔距离，科学投喂就好。",
            "图书馆门口", [4, 3, 1, 5, 4], "自习累了，就来窗台边歇一会儿；轻声打招呼，温柔相伴就好。",
        ),
        (
            15, 2, "小花生", "母", "已绝育", "约2岁", "三花",
            "温柔、文静、爱登高观景",
            "光华楼东侧假山花坛的人气三花，最喜欢稳稳蹲在深色石头上晒太阳、观察路过的同学，镜头感十足。",
            "光华楼", [4, 3, 2, 4, 4], "假山顶上的风景最好，拍照记得保持温柔距离哦。",
        ),
        (
            6, 3, "小白石", "公", "已绝育", "约2岁半", "纯白",
            "佛系、优雅、安静淡定",
            "图书馆草坪灌木丛边的雪白小猫，常安静蹲在青苔石头上听风发呆，毛发洁白干净，气质格外清冷治愈。",
            "图书馆草坪", [4, 2, 2, 4, 5], "风吹过灌木丛的时候，最适合在石头上发呆。",
        ),
        (
            25, 4, "燕尾服把把", "公", "已绝育", "约2岁", "奶牛",
            "亲人、活力满满、巡逻担当",
            "二食堂外砖石步道上的经典黑白燕尾服绅士，绿眼睛炯炯有神，一到饭点就会迈着小碎步准时来巡场。",
            "二食堂", [5, 5, 1, 5, 3], "穿上燕尾服去二食堂巡逻，今天也能准时干饭。",
        ),
        (
            38, 5, "毛绒学霸", "公", "已绝育", "约3岁", "长毛狸花",
            "稳重、独立、秋冬氛围感拉满",
            "教学楼草坪常驻的长毛狸花大猫，蓬松围脖配满地秋叶格外有校园氛围，下课常安静坐在树荫下目送同学。",
            "教学楼", [3, 3, 2, 4, 5], "落叶铺满草坪的季节，本长毛猫才算真正入场。",
        ),
        (
            51, 6, "小丫头", "母", "已绝育", "约1岁半", "狸白",
            "乖巧、机灵、亲近熟人",
            "宿舍区草坪石阶边的乖巧狸白小姑娘，白手套配粉鼻头十分讨喜，经常端正地蹲在路沿等熟悉的小伙伴路过。",
            "宿舍区", [5, 4, 2, 4, 3], "蹲在草坪石阶边，等今天第一位路过的小伙伴。",
        ),
    ]

    # Secondary classic campus cats (keep their older 2026-11-01 created_at untouched!)
    classic_cats = [
        (1, "小白团", "公", "已绝育", "约3岁", "纯白", "亲人、贪吃、爱晒太阳", "常在光华楼东侧大树与花丛旁晒太阳，圆润可爱，听到猫粮袋声音会慢悠悠踱步过来。", "光华楼", [5, 3, 1, 5, 3], "晒完太阳再考虑要不要营业。"),
        (2, "小铃铛", "母", "已绝育", "约2岁", "橘白", "机灵、温和、好奇心强", "理科图书馆门口的常驻迎宾，琥珀色眼睛清澈明亮，喜欢乖巧趴着看同学们进出。", "图书馆门口", [4, 4, 2, 4, 3], "今天也记得好好去自习哦。"),
        (3, "溜溜球", "公", "已绝育", "约4岁", "橘白", "活泼、爱舔鼻子、巡逻担当", "图书馆草坪灌木丛边的常客，雪白毛发配橘色小耳朵，拍照经常抓拍到吐舌头瞬间。", "图书馆草坪", [4, 4, 2, 4, 4], "这片草坪由我来守望。"),
        (4, "西西公主", "母", "已绝育", "约2岁", "橘白", "粘人、爱蹭腿、话多", "二食堂外围红砖路沿的人气选手，饭点准时出现，温柔不抓人。", "二食堂", [5, 4, 1, 5, 2], "干饭时间到，请自觉排队摸头。"),
        (5, "芋圆", "母", "已绝育", "约1岁半", "橘白", "文静、爱仰望阳光", "傍晚喜欢在教学楼夕阳下抬头张望，浅橘色花纹格外温柔。", "教学楼", [4, 3, 2, 4, 3], "夕阳洒在毛尖上的感觉最舒服。"),
        (9, "蓝眼彩虹", "母", "已绝育", "约2岁", "纯白", "优雅、安静、自带仙气", "图书馆草坪深处常见的一只蓝眼长毛白猫，蓝宝石般的眼睛在绿草衬托下十分惊艳。", "图书馆草坪", [4, 3, 2, 3, 4], "草坪上的微风很温柔，请轻声靠近。"),
        (10, "小年糕", "母", "已绝育", "约1岁", "橘白", "软萌、好奇、爱钻落叶堆", "二食堂附近花坛出没的新生代长毛小橘白，毛茸茸的像一颗落叶里的奶团子。", "二食堂", [4, 4, 2, 5, 2], "落叶堆里藏着今天的快乐。"),
        (11, "灰团子", "公", "已绝育", "约3岁", "狸花", "稳重、友善、纹路清晰", "教学楼连廊附近常驻的经典狸花，下课时偶尔会安静坐着听大家聊天。", "教学楼", [4, 3, 2, 3, 4], "下课铃响了，可以休息五分钟。"),
        (12, "小灰", "公", "已绝育", "约2岁半", "狸白", "慢热、乖巧、歪头杀", "宿舍区附近常见，猫协定期照护的健康小伙，看人时爱歪着脑袋。", "宿舍区", [3, 3, 3, 4, 4], "慢慢认识就好。"),
        (21, "小探探", "公", "已绝育", "约2岁", "狸花", "机敏、眼神明亮、爱观察", "光华楼庭院青砖小径常驻狸花，黄昏光线下虎斑纹路格外清晰。", "光华楼", [4, 4, 2, 4, 4], "庭院里的每一片风吹草动我都看在眼里。"),
        (23, "桂花糕", "母", "已绝育", "约1岁半", "橘白", "元气、爱晒秋日暖阳", "教学楼草坪秋日阳光里的清秀橘白，常和小伙伴们一起晒太阳。", "教学楼", [4, 4, 2, 4, 3], "秋日暖阳和落叶是绝配。"),
        (30, "黑桃皇后", "母", "已绝育", "约2岁", "三花", "端庄、亲人、气质优雅", "图书馆周边长椅常客，经典三花配色鲜明大气，经常乖巧坐姿等投喂。", "图书馆门口", [5, 3, 1, 4, 4], "晒完太阳就去长椅旁营业。"),
        (63, "椰奶冻", "母", "已绝育", "约2岁", "长毛奶牛", "温柔、软糯、蓬松大尾巴", "宿舍区鹅卵石小路旁的仙女系长毛黑白猫，大尾巴毛茸茸的特别好认。", "宿舍区", [4, 3, 2, 4, 4], "走过鹅卵石小路记得跟我挥挥手。"),
        (68, "大花生米", "公", "已绝育", "约3岁", "狸白", "憨厚、大方、爱看镜头", "光华楼花丛旁的人气狸白大脸猫，自带背景粉色小花，性格超级温和。", "光华楼", [5, 3, 1, 5, 3], "花丛旁边拍照自带滤镜。"),
        (89, "大橘宝娟", "公", "已绝育", "约3岁", "纯橘", "憨厚、干饭积极、亲人", "宿舍区步道常驻大橘，步态沉稳，深受同学们喜爱。", "宿舍区", [5, 3, 1, 5, 3], "只要有猫粮，一切都好商量。"),
        (90, "贝儿", "母", "已绝育", "约2岁", "狸花", "优雅、独立、大眼睛", "教学楼连廊旁的安静守护者，课间常在窗台下小憩。", "教学楼", [3, 3, 3, 3, 5], "下课铃声是我最好的闹钟。"),
        (92, "冰冰", "公", "已绝育", "约1岁", "狸花", "好奇、大眼睛、活泼", "图书馆附近新晋小狸花，毛纹清晰漂亮，遇到熟人会轻轻靠近。", "图书馆草坪", [4, 5, 2, 4, 3], "今天也要元气满满呀。"),
    ]

    for cid, hours_ago, nick, gender, neutered, age, color, pers, story, loc, radar, quote in hero_cats:
        dst.execute(
            """
            UPDATE cats
            SET nickname=?, gender=?, neutered=?, age_estimate=?, color=?,
                personality=?, story=?, location=?, personality_radar=?, quote=?,
                created_at=?
            WHERE id=?
            """,
            (nick, gender, neutered, age, color, pers, story, loc, json.dumps(radar), quote, ts_ago(hours=hours_ago), cid),
        )

    for cid, nick, gender, neutered, age, color, pers, story, loc, radar, quote in classic_cats:
        dst.execute(
            """
            UPDATE cats
            SET nickname=?, gender=?, neutered=?, age_estimate=?, color=?,
                personality=?, story=?, location=?, personality_radar=?, quote=?
            WHERE id=?
            """,
            (nick, gender, neutered, age, color, pers, story, loc, json.dumps(radar), quote, cid),
        )

    # Only the demo catalog receives new references. The held-out query and the
    # two community-only images must never become avatar/reference records.
    for cid, filenames in GALLERY_FILES.items():
        for order_idx, filename in enumerate(filenames):
            dst.execute(
                "INSERT INTO cat_images (cat_id, image_path, embedding_path, created_at) VALUES (?, ?, NULL, ?)",
                (cid, gallery_url(filename), ts_ago(days=8, minutes=order_idx)),
            )
    dst.execute("UPDATE cats SET avatar=? WHERE id=46", (gallery_url(GALLERY_FILES[46][0]),))

    # Load all cat image paths directly from untouched cats.avatar / cat_images
    cat_avatars: dict[int, str] = {
        row[0]: row[1]
        for row in dst.execute("SELECT id, avatar FROM cats WHERE avatar IS NOT NULL").fetchall()
    }

    # 3. Seed approved campus sightings strictly in the PAST across varied time slots
    #    (covering all 6 curated hero cats + classic cats) + 2 pending sightings for Admin demo
    spots = {
        "光华楼": (31.3001, 121.5005),
        "图书馆门口": (31.3009, 121.5037),
        "图书馆草坪": (31.3013, 121.5043),
        "二食堂": (31.2996, 121.5018),
        "教学楼": (31.2991, 121.5049),
        "宿舍区": (31.3021, 121.5012),
        "北区宿舍": (31.3041, 121.5018),
        "北区草坪": (31.3043, 121.5021),
    }
    # (cat_id, username, location, confidence, activity, note, status, spotted_by, confirmations, grade, weather, mood, days_ago, hours_ago, minutes_ago)
    sightings_seed = [
        (46, "demo", "北区宿舍", 0.96, "playing", "下课路过北区学生公寓前的石砖步道，饺子主动凑过来闻了闻手。轻轻摸头后就让它自在休息，没有围住它。", "approved", "复旦猫友小羽", 5, "S", "clear", "happy", 0, 0, 45),
        (46, "aming", "北区宿舍", 0.95, "sleeping", "在北区学生楼路牌旁拍到饺子，橘白花纹和白手套很清楚。它安静趴在步道边，我们留出通道，远远拍下这张照片。", "approved", "光草摄影师阿明", 4, "S", "sunny", "relaxed", 1, 14, 35),
        (46, "reviewer", "北区草坪", 0.94, "sleeping", "志愿者巡查看到饺子在草坪猫窝旁坐着，被毛干净，精神良好。换好饮水、检查食盆后，它仍安稳待在熟悉的位置。", "approved", "猫协审核员林栖", 4, "S", "clear", "calm", 2, 7, 15),
        (46, "ningning", "北区宿舍", 0.93, "playing", "回宿舍路上遇到饺子舒展着躺在石砖步道旁。先让它闻闻手，再轻轻摸头，眯起眼的样子让人忍不住微笑。", "approved", "南区铲屎官宁宁", 3, "A", "clear", "happy", 3, 17, 20),
        (46, "demo", "北区宿舍", 0.94, "sleeping", "在北区步道边看到饺子收好爪子打盹。看过健康档案后更放心了，没有再加零食，只安静坐在一旁陪它歇了一会儿。", "approved", "复旦猫友小羽", 4, "S", "sunny", "relaxed", 4, 13, 50),
        # All 6 curated hero cats appear in recent approved sightings across morning/noon/afternoon/evening slots
        (15, "aming", "光华楼", 0.94, "sleeping", "在光华楼东侧假山石上晒太阳，三花毛色特别漂亮，安静配合拍照。", "approved", "光草摄影师阿明", 3, "S", "sunny", "relaxed", 0, 1, 30),
        (8, "demo", "图书馆门口", 0.92, "sleeping", "自习间隙路过图书馆门口，金橘学长安稳坐在熟悉的窗台边。隔着两米轻声打招呼，它慢慢眨了眨眼，我们没有打扰它休息。", "approved", "复旦猫友小羽", 4, "S", "clear", "relaxed", 0, 1, 0),
        (6, "demo", "图书馆草坪", 0.90, "sleeping", "图书馆草坪灌木旁的石头上看到咸鱼发呆，通体雪白非常干净。", "approved", "复旦猫友小羽", 2, "A", "cloudy", "calm", 0, 7, 45),
        (25, "ningning", "二食堂", 0.93, "eating", "饭点在二食堂外砖石步道偶遇黑巧（把把），标准黑白燕尾服很好认。", "approved", "南区铲屎官宁宁", 3, "S", "sunny", "happy", 0, 11, 20),
        (38, "reviewer", "教学楼", 0.91, "playing", "教学楼秋叶草坪巡查看到柯尔施，长毛蓬松精神极佳，无外伤。", "approved", "猫协审核员林栖", 2, "S", "cloudy", "calm", 0, 15, 10),
        (51, "ningning", "宿舍区", 0.89, "playing", "宿舍区草坪石阶边偶遇丫头，乖巧端坐着看路过的同学。", "approved", "南区铲屎官宁宁", 2, "A", "sunny", "curious", 0, 19, 25),
        # Multi-day history for routes, heatmaps, and CatIntel evidence
        (15, "demo", "光华楼", 0.91, "sleeping", "午后路过光华楼花坛又遇见花生，依旧稳坐假山最高点。", "approved", "复旦猫友小羽", 2, "S", "sunny", "relaxed", 1, 3, 20),
        # For these four historical Duan Yu records, the last fields are
        # days ago + campus-local hour/minute, converted to UTC below.
        (8, "aming", "图书馆门口", 0.94, "sleeping", "图书馆窗台边，段誉把前爪收好静静休息。自习出来的同学远远看了一会儿，拍完便轻轻离开。", "approved", "光草摄影师阿明", 5, "S", "sunny", "relaxed", 1, 13, 40),
        (8, "reviewer", "图书馆草坪", 0.93, "playing", "巡查在图书馆草坪遇到段誉，步态平稳，被毛整洁，左耳耳标清楚。补好干净饮水后，它慢悠悠回到门口。", "approved", "猫协审核员林栖", 4, "S", "clear", "calm", 2, 7, 20),
        (8, "ningning", "图书馆草坪", 0.91, "playing", "下自习在草坪边遇到金橘学长散步。大家让出小路，安静看它绕过落叶，保持距离也能收获治愈。", "approved", "南区铲屎官宁宁", 3, "A", "clear", "calm", 3, 17, 10),
        (8, "demo", "图书馆门口", 0.95, "sleeping", "复习累了来窗台边透气，段誉正眯着眼小憩。看过护照里的照护记录后更加安心，没有额外投喂，只安静陪了它一小会儿。", "approved", "复旦猫友小羽", 4, "S", "sunny", "relaxed", 4, 14, 15),
        (6, "reviewer", "图书馆草坪", 0.88, "sleeping", "清晨巡查图书馆草坪，咸鱼在青苔石边打盹，呼吸平稳。", "approved", "猫协审核员林栖", 1, "A", "cloudy", "relaxed", 1, 14, 15),
        (25, "demo", "二食堂", 0.92, "eating", "二食堂避雨喂食点看到黑巧大口干饭，食欲特别好。", "approved", "复旦猫友小羽", 3, "S", "sunny", "happy", 2, 5, 10),
        (38, "aming", "教学楼", 0.90, "sleeping", "教学楼草坪银杏与落叶间拍到柯尔施，长毛围脖秋冬感满满。", "approved", "光草摄影师阿明", 2, "A", "sunny", "relaxed", 2, 11, 30),
        (51, "demo", "宿舍区", 0.87, "playing", "傍晚回宿舍路上遇到丫头，保持距离拍到清晰正脸。", "approved", "复旦猫友小羽", 2, "A", "clear", "curious", 2, 17, 5),
        (1, "aming", "光华楼", 0.92, "sleeping", "光华楼东侧大树下偶遇朱古力晒太阳，状态很放松。", "approved", "光草摄影师阿明", 2, "S", "sunny", "relaxed", 3, 6, 15),
        (2, "demo", "图书馆门口", 0.88, "playing", "图书馆门口石阶上偶遇叮当，眼神清澈很温顺。", "approved", "复旦猫友小羽", 2, "A", "cloudy", "curious", 3, 13, 40),
        (9, "aming", "图书馆草坪", 0.90, "sleeping", "草坪深处远距离拍到彩虹，蓝眼睛在阳光下太惊艳了。", "approved", "光草摄影师阿明", 3, "S", "sunny", "calm", 4, 4, 25),
        (4, "ningning", "二食堂", 0.89, "eating", "二食堂外围红砖路沿遇到西西，吃完干粮溜达着晒太阳。", "approved", "南区铲屎官宁宁", 2, "A", "sunny", "happy", 4, 10, 50),
        (21, "reviewer", "光华楼", 0.86, "playing", "光华楼庭院小径偶遇探探，虎斑纹路清晰，活力不错。", "approved", "猫协审核员林栖", 1, "A", "cloudy", "curious", 5, 8, 10),
        (68, "ningning", "光华楼", 0.88, "sleeping", "花丛边偶遇花生米，圆脸乖乖看镜头，健康状况良好。", "approved", "南区铲屎官宁宁", 2, "A", "sunny", "relaxed", 6, 5, 30),
        # Pending sightings strictly in the past for Admin review showcase
        (21, "demo", "光华楼", 0.84, "playing", "在光华楼庭院青砖旁新拍到探探，提交待猫协审核入库。", "pending", "复旦猫友小羽", 0, None, "sunny", "curious", 0, 2, 15),
        (68, "aming", "光华楼", 0.82, "sleeping", "花丛旁拍到花生米近照，请审核员复核确认。", "pending", "光草摄影师阿明", 0, None, "cloudy", "relaxed", 0, 3, 40),
    ]
    jiaozi_sighting_images = iter([
        GALLERY_FILES[46][1], GALLERY_FILES[46][3], GALLERY_FILES[46][4],
        GALLERY_FILES[46][2], COMMUNITY_FILES[0],
    ])
    for (
        cid, uname, loc, conf, act, note, status, spotted_by,
        confirmations, grade, weather, mood, d_ago, h_ago, m_ago
    ) in sightings_seed:
        lat, lng = spots[loc]
        observed_at = (
            campus_ts(d_ago, h_ago, m_ago)
            if cid in (8, 46) and d_ago > 0
            else ts_ago(days=d_ago, hours=h_ago, minutes=m_ago)
        )
        dst.execute(
            """
            INSERT INTO sightings (
                cat_id, user_id, image_path, location, location_name, latitude, longitude,
                confidence, activity_type, note, status, spotted_by, confirmations, grade,
                weather, mood, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                cid, user_ids[uname], gallery_url(next(jiaozi_sighting_images)) if cid == 46 else cat_avatars.get(cid), loc, loc, lat, lng,
                conf, act, note, status, spotted_by, confirmations, grade,
                weather, mood, observed_at,
            ),
        )

    # 4. Seed community posts strictly in the PAST with real multi-photo posts.
    # (username, topic, content, tags_list, related_cat_id, image_cat_ids, days_ago, hours_ago, minutes_ago)
    posts_seed = [
        (
            "aming", "daily",
            "北区学生楼前的饺子，摸头就会眯眼笑。翻出这几次偶遇：路牌旁安静趴着、石砖步道上舒展身体、草坪猫窝边晒太阳，每一张都有同学们温柔陪伴。科学投喂、不喂高盐食物，愿它一直自在地做北区巡逻员。",
            ["#北区饺子", "#校园偶遇", "#文明吸猫"],
            46, [46], 0, 0, 35,
        ),
        (
            "demo", "daily",
            "图书馆门口的阳光窗台，今天也有金橘学长。翻到午后拍下的段誉，想起自习间隙那一小段安静陪伴。拍照识猫核对了双图，护照里的绝育、疫苗和驱虫记录也清清楚楚。轻声招呼、保持距离，就是我们送给它的温柔。",
            ["#金橘学长", "#图书馆", "#文明吸猫"],
            8, [8], 0, 0, 50,
        ),
        (
            "aming", "daily",
            "下午在光华楼东侧假山石上偶遇花生，圆滚滚的三花在深色岩石和绿植映衬下太上镜了，保持两米距离拍完就悄悄走啦。",
            ["#今日份猫猫", "#光华楼", "#治愈瞬间"],
            15, [15], 0, 2, 0,
        ),
        (
            "ningning", "find",
            "请问大家最近在二食堂外砖石步道附近有见到黑巧（把把）吗？上午路过喂食点没看到这只穿着黑白燕尾服的小家伙，想确认下近况。",
            ["#二食堂", "#寻猫近况", "#求助"],
            25, [25], 1, 3, 0,
        ),
        (
            "reviewer", "health",
            "【秋冬季校园猫照护提醒】近期气温下降，请大家不要随意投喂牛奶、火腿肠等高盐食物；如发现猫咪打喷嚏或外伤，欢迎通过社区“健康互助”或管理端反馈，猫协会尽快跟进。",
            ["#健康互助", "#科学喂食"],
            None, [], 2, 4, 0,
        ),
        (
            "aming", "suggest",
            "建议在寻猫路线里增加“傍晚推荐”的暖心提示，冬天太阳落山早，方便同学下晚课后顺路看一眼图书馆草坪的咸鱼和教学楼的柯尔施。",
            ["#功能建议", "#寻猫路线"],
            None, [], 3, 6, 0,
        ),
    ]
    post_ids: list[int] = []
    for uname, topic, content, tags_list, rel_cat, img_cids, d_ago, h_ago, m_ago in posts_seed:
        created = ts_ago(days=d_ago, hours=h_ago, minutes=m_ago)
        cur = dst.execute(
            """
            INSERT INTO posts (user_id, topic, content, tags, related_cat_id, status, likes_count, comments_count, post_type, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 'normal', 0, 0, 'discussion', ?, ?)
            """,
            (user_ids[uname], topic, content, json.dumps(tags_list, ensure_ascii=False), rel_cat, created, created),
        )
        pid = int(cur.lastrowid)
        post_ids.append(pid)
        image_paths = (
            [gallery_url(GALLERY_FILES[46][i]) for i in (3, 0, 4)]
            if rel_cat == 46 else [cat_avatars.get(img_cid) for img_cid in img_cids]
        )
        for order_idx, img_path in enumerate(image_paths):
            if img_path:
                dst.execute(
                    "INSERT INTO post_images (post_id, image_path, sort_order) VALUES (?, ?, ?)",
                    (pid, img_path, order_idx),
                )

    comments_seed = [
        (post_ids[0], "demo", "下课路过也被它主动贴贴了，眯眼笑的样子太治愈。先让它闻闻手，再轻轻摸头就好。", 0, 0, 29),
        (post_ids[0], "reviewer", "饺子的绝育、疫苗和驱虫记录都已归档，北区志愿者会继续定期照护。谢谢大家保持温柔距离。", 0, 0, 24),
        (post_ids[0], "ningning", "照片里的北区路牌太熟悉啦！请大家不要围住它，也别喂牛奶和高盐零食，让它自在休息。", 0, 0, 19),
        (post_ids[0], "aming", "会的，拍完就把通道让出来。能和大家一起留下它不同时候的样子，真好。", 0, 0, 10),
        (post_ids[1], "aming", "自习出来也遇见它了，金色毛毛在窗台边亮亮的。隔着两米看一眼，心情就放松了。", 0, 0, 38),
        (post_ids[1], "reviewer", "段誉已绝育并有左耳耳标，疫苗、驱虫记录都在护照里。状态稳定，谢谢大家温柔陪伴。", 0, 0, 30),
        (post_ids[1], "ningning", "同学们记得科学投喂，不喂牛奶和高盐食物，也别围住它；让学长安心休息。", 0, 0, 22),
        (post_ids[1], "demo", "收到！下次自习路过继续轻声打招呼，能把这些小小相遇留下来真好。", 0, 0, 12),
        (post_ids[2], "demo", "花生每次蹲在假山石上都像在拍校园杂志封面，拍得太清楚啦！", 0, 1, 35),
        (post_ids[2], "ningning", "文明吸猫点赞，不打扰是最好的陪伴。", 0, 1, 10),
        (post_ids[3], "reviewer", "中午刚在二食堂东侧喂食点看到黑巧（把把），状态很好，吃完干粮就去巡逻了。", 1, 1, 40),
        (post_ids[4], "demo", "收到！已经收藏这条照护提醒，会转发给寝室同学一起注意。", 2, 2, 20),
    ]
    for pid, uname, text, d_ago, h_ago, m_ago in comments_seed:
        dst.execute(
            "INSERT INTO post_comments (post_id, user_id, content, created_at) VALUES (?, ?, ?, ?)",
            (pid, user_ids[uname], text, ts_ago(days=d_ago, hours=h_ago, minutes=m_ago)),
        )

    likes_seed = [
        (post_ids[2], "demo"), (post_ids[2], "reviewer"), (post_ids[2], "ningning"),
        (post_ids[3], "demo"), (post_ids[3], "aming"),
        (post_ids[4], "demo"), (post_ids[4], "aming"), (post_ids[4], "ningning"),
        (post_ids[5], "reviewer"),
    ]
    likes_seed.extend((post_ids[0], username) for username in user_ids)
    likes_seed.extend((post_ids[1], username) for username in user_ids)
    for pid, uname in likes_seed:
        dst.execute("INSERT INTO post_likes (post_id, user_id) VALUES (?, ?)", (pid, user_ids[uname]))

    for pid in post_ids:
        lc = dst.execute("SELECT COUNT(*) FROM post_likes WHERE post_id = ?", (pid,)).fetchone()[0]
        cc = dst.execute("SELECT COUNT(*) FROM post_comments WHERE post_id = ?", (pid,)).fetchone()[0]
        dst.execute("UPDATE posts SET likes_count = ?, comments_count = ? WHERE id = ?", (lc, cc, pid))

    # 5. Seed health records for hero cats & classic cats, feeding points, follows, and one pending discovery
    health_seed = [
        (46, "sterilization", "已绝育 · 耳标已记录", "猫协定点合作医院完成绝育与耳标登记，术后留观后放归北区，恢复良好，志愿者持续随访。", "北区宿舍", 96),
        (46, "vaccine", "年度妙三多核心疫苗接种", "完成年度核心疫苗接种，被毛整洁、精神与食欲良好，北区照护志愿者已记录随访情况。", "北区宿舍", 43),
        (46, "deworm", "秋冬季体内外驱虫与常规体检", "按体重完成体内外驱虫，常规检查体重稳定、口腔健康，未见明显外伤，继续定点补水与科学投喂。", "北区宿舍", 14),
        (15, "sterilization", "已完成绝育与左耳剪耳标记", "猫协定点合作医院完成绝育手术，术后恢复良好。", "光华楼", 110),
        (15, "vaccine", "年度妙三多疫苗接种", "状态健康，三花毛色亮泽，食欲与精神俱佳。", "光华楼", 35),
        (8, "sterilization", "已绝育 · 左耳耳标已记录", "猫协定点合作医院完成绝育与左耳耳标标记，术后留观一周后放归图书馆门口，恢复极佳。", "图书馆门口", 95),
        (8, "vaccine", "年度妙三多核心疫苗接种", "完成年度核心疫苗接种，随访被毛光泽、精神与食欲良好，照护记录由猫协归档。", "图书馆门口", 42),
        (8, "deworm", "秋冬季体内外驱虫与常规体检", "按体重完成体内外驱虫并进行常规体检，体重稳定、口腔健康，未见明显外伤。", "图书馆门口", 14),
        (6, "checkup", "秋季常规健康体检", "口腔、被毛与体重指标均正常。", "图书馆草坪", 22),
        (25, "vaccine", "年度妙三多疫苗接种", "活力充沛，无外伤，二食堂片区常驻健康记录。", "二食堂", 28),
        (38, "deworm", "长毛猫秋季驱虫与毛发护理", "已完成体外驱虫并检查底毛，状态良好。", "教学楼", 14),
        (51, "sterilization", "已完成绝育与耳标记录", "术后恢复极佳，宿舍区志愿者定期随访。", "宿舍区", 65),
        (1, "vaccine", "年度妙三多疫苗接种", "状态健康，食欲与精神俱佳。", "光华楼", 45),
    ]
    for cid, rtype, title, desc, loc, d_ago in health_seed:
        rdate = ts_ago(days=d_ago, hours=4)
        dst.execute(
            """
            INSERT INTO health_records (cat_id, record_type, title, description, record_date, location, status, created_at, created_by)
            VALUES (?, ?, ?, ?, ?, ?, 'active', ?, ?)
            """,
            (cid, rtype, title, desc, rdate, loc, rdate, admin_id),
        )

    feeding_seed = [
        ("光华楼东侧草坪喂食点", "定点投放干粮与干净饮水，请勿遗留包装袋。", 31.3001, 121.5005),
        ("图书馆门口北侧喂食点", "早晚由志愿者定期补水换粮。", 31.3009, 121.5037),
        ("二食堂外围避雨喂食点", "设有防雨食盆，附近常驻多只绝育猫。", 31.2996, 121.5018),
        ("宿舍区花坛喂食点", "请保持周边整洁，避免投喂人类高盐食物。", 31.3021, 121.5012),
        ("北区草坪猫窝照护点", "北区志愿者定期补水、清洁食盆，请不要围住猫咪或额外投放高盐食物。", 31.3043, 121.5021),
    ]
    for name, desc, lat, lng in feeding_seed:
        dst.execute(
            """
            INSERT INTO feeding_points (name, description, latitude, longitude, is_active, created_at, campus_id)
            VALUES (?, ?, ?, ?, 1, ?, 1)
            """,
            (name, desc, lat, lng, ts_ago(days=25, hours=3)),
        )

    # Follow curated hero cats for demo user
    for idx, (cid, *_rest) in enumerate(hero_cats):
        dst.execute(
            "INSERT INTO user_cat_follows (user_id, cat_id, created_at) VALUES (?, ?, ?)",
            (user_ids["demo"], cid, ts_ago(days=2, hours=idx + 1)),
        )

    dst.execute(
        """
        INSERT INTO discoveries (image_path, location_name, latitude, longitude, note, status, created_at, user_id)
        VALUES (?, ?, ?, ?, ?, 'pending', ?, ?)
        """,
        (cat_avatars.get(12), "教学楼", 31.2991, 121.5049, "教学楼西侧发现一只狸白小猫，耳朵完整，待猫协复核是否新入校。", ts_ago(hours=3, minutes=15), user_ids["demo"]),
    )

    assert dst.execute("SELECT id, reference_id, name FROM cats ORDER BY id").fetchall() == protected_rows["identities"]
    original_image_ids = [row[0] for row in protected_rows["cat_images"]]
    placeholders = ",".join("?" for _ in original_image_ids)
    assert dst.execute(f"SELECT * FROM cat_images WHERE id IN ({placeholders}) ORDER BY id", original_image_ids).fetchall() == protected_rows["cat_images"]
    assert dst.execute("SELECT COUNT(*) FROM cat_images").fetchone()[0] == len(original_image_ids) + 11
    assert dst.execute("SELECT COUNT(*) FROM cat_images WHERE cat_id=46").fetchone()[0] == 7
    assert dst.execute("SELECT COUNT(*) FROM cat_images WHERE cat_id=12").fetchone()[0] == 6
    for excluded in [HELD_OUT_QUERY, *COMMUNITY_FILES]:
        assert not dst.execute("SELECT id FROM cat_images WHERE image_path LIKE ?", (f"%{excluded}%",)).fetchall()
        assert not dst.execute("SELECT id FROM cats WHERE avatar LIKE ?", (f"%{excluded}%",)).fetchall()
    catalog_after = dst.execute("SELECT * FROM reference_catalog ORDER BY id").fetchall()
    assert [row[:2] for row in catalog_after] == [row[:2] for row in protected_rows["reference_catalog"]]
    # Existing official triggers advance the generation for each inserted photo.
    assert catalog_after[0][2] == protected_rows["reference_catalog"][0][2] + 11
    assert dst.execute("SELECT COUNT(*) FROM sightings WHERE cat_id=8 AND status='approved'").fetchone()[0] == 5
    assert dst.execute("SELECT COUNT(*) FROM health_records WHERE cat_id=8").fetchone()[0] == 3
    assert dst.execute("SELECT COUNT(*) FROM sightings WHERE cat_id=46 AND status='approved'").fetchone()[0] == 5
    assert dst.execute("SELECT COUNT(DISTINCT image_path) FROM sightings WHERE cat_id=46").fetchone()[0] == 5
    assert dst.execute("SELECT COUNT(*) FROM health_records WHERE cat_id=46").fetchone()[0] == 3
    assert dst.execute("SELECT id FROM cats ORDER BY created_at DESC LIMIT 2").fetchall() == [(46,), (8,)]
    assert dst.execute("SELECT related_cat_id FROM posts ORDER BY created_at DESC LIMIT 2").fetchall() == [(46,), (8,)]
    assert not dst.execute("PRAGMA foreign_key_check").fetchall()
    dst.commit()
    integrity = dst.execute("PRAGMA integrity_check").fetchone()[0]
    counts = {
        t: dst.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        for t in [
            "users", "cats", "cat_images", "sightings", "posts",
            "post_images", "post_comments", "health_records",
            "feeding_points", "user_cat_follows", "discoveries",
        ]
    }
    dst.close()
    print("Demo DB created:", DEMO_DB)
    print("Integrity:", integrity)
    print("Counts:", counts)


def cli() -> None:
    global REPO, BACKEND, SOURCE_DB, OUT_DIR, DEMO_DB, DEMO_UPLOADS, ARCHIVE_IMAGES, DEMO_PASSWORD, REVIEW_PASSWORD
    parser = argparse.ArgumentParser(description="Build an isolated multi-photo demo from a read-only source database and local audited image assets.")
    parser.add_argument("--repo", type=Path, default=REPO, help="Repository root (auto-detected from script location)")
    parser.add_argument("--source-db", type=Path, help="Read-only source database, preferably the untouched pre-enrichment backup")
    parser.add_argument("--out-dir", type=Path, help="Output folder; defaults to the repository sibling demo-showcase")
    parser.add_argument("--archive-dir", type=Path, help="Audited source-image folder; defaults to artifacts/campus/source-audit/archive-images/uploads/cats")
    parser.add_argument("--demo-password", default=os.environ.get("DEMO_PASSWORD"), help="Explicit demo account password; preferably use DEMO_PASSWORD environment variable")
    parser.add_argument("--review-password", default=os.environ.get("REVIEW_PASSWORD"), help="Explicit reviewer password; preferably use REVIEW_PASSWORD environment variable")
    parser.add_argument("--assets-only", action="store_true", help="Only copy and prepare image assets, without modifying a database")
    parser.add_argument("--database-only", action="store_true", help="Only build the database, using image assets already prepared in the output folder")
    args = parser.parse_args()
    if args.assets_only and args.database_only:
        parser.error("--assets-only and --database-only are mutually exclusive")
    if not args.assets_only and (not args.demo_password or not args.review_password):
        parser.error("Provide DEMO_PASSWORD and REVIEW_PASSWORD or both explicit password options; no default credentials are embedded")
    REPO = args.repo.resolve()
    BACKEND = REPO / "cat-backend"
    SOURCE_DB = (args.source_db or BACKEND / "data" / "cat_community.db").resolve()
    OUT_DIR = (args.out_dir or REPO.parent / "demo-showcase").resolve()
    DEMO_DB = OUT_DIR / "demo_cat_community.db"
    DEMO_UPLOADS = OUT_DIR / "demo-uploads"
    ARCHIVE_IMAGES = (args.archive_dir or REPO / "artifacts" / "campus" / "source-audit" / "archive-images" / "uploads" / "cats").resolve()
    DEMO_PASSWORD, REVIEW_PASSWORD = args.demo_password or "", args.review_password or ""
    if not args.database_only:
        prepare_demo_assets()
    if not args.assets_only:
        main()


if __name__ == "__main__":
    cli()
