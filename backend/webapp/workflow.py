"""Persistent update checks, approved plans, and cancellable background jobs."""

from __future__ import annotations

import json
import os
import queue
import signal
import subprocess
import sys
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from pymysql.err import IntegrityError

from ingestion.database import APP_ROOT, connect
from webapp.planning import (build_plan, build_jinjiang_plan, candidate_validation_errors,
                             jinjiang_candidate_validation_errors, sha256_file)


WORKER_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="novelscope")
PROCESS_LOCK = threading.Lock()
RUNNING_PROCESSES: dict[str, subprocess.Popen] = {}
CHECK_TTL_MINUTES = 15
FANQIE_EXPECTED_RANK_ROWS = 30


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def _decode_json(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    return value


def init_workflow() -> None:
    """Mark persisted in-flight tasks interrupted after a single-process restart."""
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """UPDATE web_task SET status='failed', phase='interrupted',
                     active_slot=NULL, finished_at_utc=%s,
                     error_text=COALESCE(error_text, '服务重启时任务仍未结束；请重新检查或重试')
                   WHERE status IN ('queued','running')""",
                (utcnow(),),
            )
            cursor.execute(
                """UPDATE `update_check` c JOIN web_task t ON t.task_id=c.web_task_id
                   SET c.check_status='failed', c.completed_at_utc=%s,
                       c.error_text=COALESCE(c.error_text, t.error_text)
                   WHERE c.check_status IN ('queued','running') AND t.status='failed'""",
                (utcnow(),),
            )
            cursor.execute(
                """UPDATE `update_plan` p JOIN web_task t ON t.task_id=p.latest_task_id
                   SET p.plan_status='failed'
                   WHERE p.plan_status='executing' AND t.status='failed'"""
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _append_log(task_id: str, message: str, level: str = "info") -> None:
    clean = message.rstrip()
    if not clean:
        return
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT COALESCE(MAX(sequence_no),0)+1 AS next_no FROM web_task_log WHERE task_id=%s", (task_id,))
            seq = int(cursor.fetchone()["next_no"])
            cursor.execute(
                "INSERT INTO web_task_log (task_id,sequence_no,log_level,message,occurred_at_utc) VALUES (%s,%s,%s,%s,%s)",
                (task_id, seq, level, clean[:8000], utcnow()),
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _set_task(task_id: str, *, status: str | None = None, phase: str | None = None,
              result: Any = None, error: str | None = None, crawl_task_id: int | None = None,
              started: bool = False, finished: bool = False) -> None:
    assignments = ["active_slot=NULL"] if finished else []
    values: list[Any] = []
    if status is not None:
        assignments.append("status=%s")
        values.append(status)
    if phase is not None:
        assignments.append("phase=%s")
        values.append(phase)
    if result is not None:
        assignments.append("result_json=%s")
        values.append(_json(result))
    if error is not None:
        assignments.append("error_text=%s")
        values.append(error[:8000])
    if crawl_task_id is not None:
        assignments.append("crawl_task_id=%s")
        values.append(crawl_task_id)
    if started:
        assignments.append("started_at_utc=COALESCE(started_at_utc,%s)")
        values.append(utcnow())
    if finished:
        assignments.append("finished_at_utc=%s")
        values.append(utcnow())
    if not assignments:
        return
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(f"UPDATE web_task SET {', '.join(assignments)} WHERE task_id=%s", tuple(values + [task_id]))
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _cancel_requested(task_id: str) -> bool:
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT cancel_requested FROM web_task WHERE task_id=%s", (task_id,))
            row = cursor.fetchone()
            return bool(row and row["cancel_requested"])
    finally:
        connection.close()


def _run_command(task_id: str, args: list[str]) -> tuple[int, dict[str, Any] | None, bool]:
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    process = subprocess.Popen(
        args,
        cwd=APP_ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0,
    )
    with PROCESS_LOCK:
        RUNNING_PROCESSES[task_id] = process
    lines: queue.Queue[str | None] = queue.Queue()

    def read_lines() -> None:
        assert process.stdout is not None
        for line in process.stdout:
            lines.put(line)
        lines.put(None)

    reader = threading.Thread(target=read_lines, name=f"task-log-{task_id[:8]}", daemon=True)
    reader.start()
    result_json = None
    eof = False
    cancelled = False
    try:
        while not eof or process.poll() is None:
            if _cancel_requested(task_id) and process.poll() is None:
                cancelled = True
                _append_log(task_id, "收到取消请求，正在停止子进程", "warning")
                try:
                    if os.name == "nt":
                        process.send_signal(signal.CTRL_BREAK_EVENT)
                    else:
                        process.terminate()
                except OSError:
                    process.terminate()
                try:
                    process.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    process.kill()
                break
            try:
                line = lines.get(timeout=0.4)
            except queue.Empty:
                continue
            if line is None:
                eof = True
                continue
            stripped = line.rstrip("\r\n")
            if stripped.startswith("AIBOOK_RESULT="):
                try:
                    result_json = json.loads(stripped.split("=", 1)[1])
                except json.JSONDecodeError:
                    _append_log(task_id, "无法解析子进程结果摘要", "warning")
            elif stripped:
                lowered = stripped.lower()
                level = "error" if "失败" in stripped or "error" in lowered or "❌" in stripped else "info"
                _append_log(task_id, stripped, level)
        code = process.wait()
        reader.join(timeout=1)
        return code, result_json, cancelled
    finally:
        with PROCESS_LOCK:
            RUNNING_PROCESSES.pop(task_id, None)
        if process.stdout:
            process.stdout.close()


def _mark_check_error(check_id: str, task_id: str, message: str, *, cancelled: bool = False) -> None:
    status = "cancelled" if cancelled else "failed"
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE `update_check` SET check_status=%s, error_text=%s, completed_at_utc=%s WHERE check_id=%s",
                (status, message[:8000], utcnow(), check_id),
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
    _set_task(task_id, status=status, phase=status, error=message, finished=True)
    _append_log(task_id, message, "warning" if cancelled else "error")


def _mark_check_partial(check_id: str, task_id: str, candidate: Path,
                        result: dict[str, Any], message: str) -> None:
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """UPDATE `update_check` SET check_status='partial',candidate_file=%s,
                     candidate_sha256=%s,result_json=%s,error_text=%s,completed_at_utc=%s
                   WHERE check_id=%s""",
                (str(candidate.resolve()), result["candidate_sha256"], _json(result), message[:8000], utcnow(), check_id),
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
    _set_task(task_id, status="partial", phase="partial", result=result, error=message, finished=True)
    _append_log(task_id, message, "warning")


def _run_check(check_id: str, platform_id: int, rank_definition_id: int,
               rank_definition_code: str, platform_code: str = "fanqie") -> None:
    task_id = check_id
    _set_task(task_id, status="running", phase="scraping", started=True)
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE `update_check` SET check_status='running' WHERE check_id=%s", (check_id,))
        connection.commit()
    finally:
        connection.close()

    extension = "json" if platform_code == "jjwxc" else "csv"
    candidate = APP_ROOT / "exports" / "update_checks" / f"{check_id}.{extension}"
    if platform_code == "jjwxc":
        command = [sys.executable, "-m", "ingestion.cli", "scrape-jinjiang", "--limit", "3",
                   "--export-path", str(candidate), "--machine"]
    else:
        command = [sys.executable, "-m", "ingestion.cli", "scrape-fanqie", "--export-path", str(candidate),
                   "--rank-definition-code", rank_definition_code, "--machine"]
    _append_log(task_id, f"Running read-only update check for {platform_code}")
    try:
        code, export_result, cancelled = _run_command(task_id, command)
        if cancelled:
            _mark_check_error(check_id, task_id, "检查已取消", cancelled=True)
            return
        if code != 0 or not export_result or not candidate.is_file():
            raise RuntimeError(f"爬虫检查进程失败（exit={code}）")
        _set_task(task_id, phase="planning")
        _append_log(task_id, "采集文件已生成，正在与当前作品及最新榜单快照比较")
        plan_payload = (build_jinjiang_plan(candidate, platform_id, rank_definition_id)
                        if platform_code == "jjwxc" else build_plan(candidate, platform_id, rank_definition_id))
        plan_payload["crawler_rows"] = export_result.get("crawler_rows", 0)
        validation_errors = (jinjiang_candidate_validation_errors({
            **plan_payload, "records": json.loads(candidate.read_text(encoding="utf-8"))
        }) if platform_code == "jjwxc" else candidate_validation_errors(plan_payload, FANQIE_EXPECTED_RANK_ROWS))
        if validation_errors:
            _mark_check_partial(check_id, task_id, candidate, plan_payload,
                                "检查部分成功，未生成可执行计划：" + "；".join(validation_errors))
            return
        plan_id = str(uuid.uuid4())
        expires_at = utcnow() + timedelta(minutes=CHECK_TTL_MINUTES)
        connection = connect()
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    """UPDATE `update_check` SET check_status='complete', candidate_file=%s,
                         candidate_sha256=%s, result_json=%s, completed_at_utc=%s
                       WHERE check_id=%s""",
                    (
                        str(candidate.resolve()),
                        plan_payload["candidate_sha256"],
                        _json(plan_payload),
                        utcnow(),
                        check_id,
                    ),
                )
                cursor.execute(
                    """INSERT INTO `update_plan`
                       (plan_id,check_id,plan_version,plan_status,candidate_sha256,
                        expires_at_utc,payload_json,created_at_utc)
                       VALUES (%s,%s,1,'ready',%s,%s,%s,%s)""",
                    (plan_id, check_id, plan_payload["candidate_sha256"], expires_at, _json(plan_payload), utcnow()),
                )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()
        _set_task(task_id, status="succeeded", phase="ready", result={"check_id": check_id, "plan_id": plan_id}, finished=True)
        _append_log(task_id, f"检查完成：{len(plan_payload['new_works'])} 个新作品，{len(plan_payload['rank_changes'])} 个排名变化，{len(plan_payload['detail_refresh'])} 个详情刷新对象，{len(plan_payload['exceptions'])} 个异常")
    except Exception as exc:
        _mark_check_error(check_id, task_id, f"更新检查失败：{exc}")


def start_update_check(platform_code: str, rank_definition_id: int, request_key: str) -> dict[str, Any]:
    if platform_code not in ("fanqie", "jjwxc"):
        raise HTTPException(422, detail="该平台尚未完成入库适配验证，不能执行更新检查")
    connection = connect()
    task_id = str(uuid.uuid4())
    now = utcnow()
    scope_key = f"check:{platform_code}:{rank_definition_id}"
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT task_id,status FROM web_task WHERE request_key=%s",
                (request_key,),
            )
            replay = cursor.fetchone()
            if replay:
                connection.rollback()
                return {"check_id": replay["task_id"], "task_id": replay["task_id"], "status": replay["status"], "replayed": True}
            cursor.execute(
                """SELECT p.platform_id,rd.definition_code FROM rank_definition rd
                   JOIN platform p USING(platform_id)
                   WHERE rd.rank_definition_id=%s AND p.platform_code=%s
                     AND rd.is_active=1 AND rd.check_supported=1""",
                (rank_definition_id, platform_code),
            )
            board = cursor.fetchone()
            if not board:
                raise HTTPException(422, detail="所选榜单未登记或未接入")
            cursor.execute(
                """INSERT INTO web_task
                   (task_id,task_type,entity_id,scope_key,active_slot,request_key,
                    status,phase,created_at_utc)
                   VALUES (%s,'update_check',%s,%s,1,%s,'queued','queued',%s)""",
                (task_id, task_id, scope_key, request_key, now),
            )
            cursor.execute(
                """INSERT INTO `update_check`
                   (check_id,web_task_id,platform_id,rank_definition_id,check_status,created_at_utc)
                   VALUES (%s,%s,%s,%s,'queued',%s)""",
                (task_id, task_id, int(board["platform_id"]), rank_definition_id, now),
            )
        connection.commit()
    except IntegrityError:
        connection.rollback()
        connection.close()
        active = get_active_task(scope_key)
        raise HTTPException(409, detail={"message": "同一榜单范围已有更新检查正在执行", "active_task": active})
    except Exception:
        connection.rollback()
        connection.close()
        raise
    else:
        connection.close()
    _append_log(task_id, "检查任务已排队")
    WORKER_POOL.submit(_run_check, task_id, int(board["platform_id"]), rank_definition_id,
                       board["definition_code"], platform_code)
    return {"check_id": task_id, "task_id": task_id, "status": "queued", "replayed": False}


def start_qidian_crawl(rank_definition_id: int, request_key: str, limit: int = 3) -> dict[str, Any]:
    """Queue a deliberately small direct crawl for the verified Qidian board."""
    if limit < 1 or limit > 5:
        raise HTTPException(422, detail="本轮起点采集范围限制为 1 到 5 本")
    connection = connect()
    task_id = str(uuid.uuid4())
    now = utcnow()
    scope_key = f"crawl:qidian:{rank_definition_id}"
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT task_id,status FROM web_task WHERE request_key=%s", (request_key,))
            replay = cursor.fetchone()
            if replay:
                connection.rollback()
                return {"task_id": replay["task_id"], "status": replay["status"], "replayed": True}
            cursor.execute(
                """SELECT p.platform_id,rd.definition_code FROM rank_definition rd
                   JOIN platform p USING(platform_id)
                   WHERE rd.rank_definition_id=%s AND p.platform_code='qidian'
                     AND rd.definition_code='sign_new_book_chn21' AND rd.is_active=1
                     AND rd.execute_supported=1""",
                (rank_definition_id,),
            )
            target = cursor.fetchone()
            if not target:
                raise HTTPException(422, detail="当前仅开放起点签约新书榜 chn21")
            cursor.execute(
                """INSERT INTO web_task
                   (task_id,task_type,entity_id,scope_key,active_slot,request_key,status,phase,created_at_utc)
                   VALUES (%s,'platform_crawl',%s,%s,1,%s,'queued','queued',%s)""",
                (task_id, str(rank_definition_id), scope_key, request_key, now),
            )
        connection.commit()
    except IntegrityError:
        connection.rollback()
        active = get_active_task(scope_key)
        raise HTTPException(409, detail={"message": "该榜单已有采集任务正在执行", "active_task": active})
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
    _append_log(task_id, f"已排队：起点签约新书榜，最多 {limit} 本")
    WORKER_POOL.submit(_run_qidian_crawl, task_id, rank_definition_id, limit)
    return {"task_id": task_id, "status": "queued", "replayed": False}


def _run_qidian_crawl(task_id: str, rank_definition_id: int, limit: int) -> None:
    code = "sign_new_book_chn21"
    batch_key = f"webtask:{task_id}"
    try:
        _set_task(task_id, status="running", phase="crawling", started=True)
        _append_log(task_id, "调用起点爬虫并直接传递结构化记录至统一入库服务")
        command = [sys.executable, "-m", "ingestion.cli", "crawl-qidian",
                   "--rank-definition-code", code, "--batch-key", batch_key,
                   "--limit", str(limit), "--machine"]
        result_code, result, cancelled = _run_command(task_id, command)
        if cancelled:
            _set_task(task_id, status="cancelled", phase="cancelled", finished=True)
            return
        if result_code not in (0, 2) or result is None:
            raise RuntimeError(f"Qidian crawl subprocess failed (exit={result_code})")
        connection = connect()
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT crawl_task_id FROM crawl_task WHERE idempotency_key=%s", (f"qidian:{code}:{batch_key}",))
                row = cursor.fetchone()
                crawl_task_id = int(row["crawl_task_id"]) if row else None
        finally:
            connection.close()
        status = "partial" if result.get("failed_rows", 0) or result.get("task_status") == "partial" else "succeeded" if result.get("task_status") == "complete" else "failed"
        _set_task(task_id, status=status, phase=status, result=result, crawl_task_id=crawl_task_id, finished=True)
        _append_log(task_id, f"起点采集完成：抓取 {result.get('crawler_rows', 0)}，入库 {result.get('saved_rows', 0)}，失败 {result.get('failed_rows', 0)}；质量 {result.get('quality_status', 'unknown')}")
    except Exception as exc:
        _set_task(task_id, status="failed", phase="failed", error=str(exc), finished=True)
        _append_log(task_id, f"起点采集失败：{exc}", "error")


def start_qimao_crawl(rank_definition_id: int, request_key: str, limit: int = 3) -> dict[str, Any]:
    """Queue a small direct crawl for the verified Qimao monthly board."""
    if limit < 1 or limit > 3:
        raise HTTPException(422, detail="七猫首轮采集范围限制为 1 到 3 本")
    connection = connect()
    task_id = str(uuid.uuid4())
    scope_key = f"crawl:qimao:{rank_definition_id}"
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT task_id,status FROM web_task WHERE request_key=%s", (request_key,))
            replay = cursor.fetchone()
            if replay:
                connection.rollback()
                return {"task_id": replay["task_id"], "status": replay["status"], "replayed": True}
            cursor.execute(
                """SELECT p.platform_id,rd.definition_code FROM rank_definition rd
                   JOIN platform p USING(platform_id)
                   WHERE rd.rank_definition_id=%s AND p.platform_code='qimao'
                     AND rd.definition_code='boy_hot_month' AND rd.is_active=1 AND rd.execute_supported=1""",
                (rank_definition_id,),
            )
            target = cursor.fetchone()
            if not target:
                raise HTTPException(422, detail="当前仅开放七猫男频大热月榜")
            cursor.execute(
                """INSERT INTO web_task
                   (task_id,task_type,entity_id,scope_key,active_slot,request_key,status,phase,created_at_utc)
                   VALUES (%s,'platform_crawl',%s,%s,1,%s,'queued','queued',%s)""",
                (task_id, str(rank_definition_id), scope_key, request_key, utcnow()),
            )
        connection.commit()
    except IntegrityError:
        connection.rollback()
        active = get_active_task(scope_key)
        raise HTTPException(409, detail={"message": "该七猫榜单已有采集任务正在执行", "active_task": active})
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
    _append_log(task_id, f"已排队：七猫男频大热月榜，最多采集 {limit} 本")
    WORKER_POOL.submit(_run_qimao_crawl, task_id, rank_definition_id, limit)
    return {"task_id": task_id, "status": "queued", "replayed": False}


def _run_qimao_crawl(task_id: str, rank_definition_id: int, limit: int) -> None:
    code = "boy_hot_month"
    batch_key = f"webtask:{task_id}"
    try:
        _set_task(task_id, status="running", phase="crawling", started=True)
        _append_log(task_id, "调用七猫爬虫并将结构化记录传入统一入库服务")
        command = [sys.executable, "-m", "ingestion.cli", "crawl-qimao",
                   "--rank-definition-code", code, "--batch-key", batch_key,
                   "--limit", str(limit), "--machine"]
        result_code, result, cancelled = _run_command(task_id, command)
        if cancelled:
            _set_task(task_id, status="cancelled", phase="cancelled", finished=True)
            return
        if result_code not in (0, 2) or result is None:
            raise RuntimeError(f"Qimao crawl subprocess failed (exit={result_code})")
        connection = connect()
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT crawl_task_id FROM crawl_task WHERE idempotency_key=%s", (f"qimao:{code}:{batch_key}",))
                row = cursor.fetchone()
                crawl_task_id = int(row["crawl_task_id"]) if row else None
        finally:
            connection.close()
        status = "partial" if result.get("failed_rows", 0) or result.get("task_status") == "partial" else "succeeded" if result.get("task_status") == "complete" else "failed"
        _set_task(task_id, status=status, phase=status, result=result, crawl_task_id=crawl_task_id, finished=True)
        _append_log(task_id, f"七猫采集完成：抓取 {result.get('crawler_rows', 0)}，入库 {result.get('saved_rows', 0)}，失败 {result.get('failed_rows', 0)}；质量 {result.get('quality_status', 'unknown')}")
    except Exception as exc:
        _set_task(task_id, status="failed", phase="failed", error=str(exc), finished=True)
        _append_log(task_id, f"七猫采集失败：{exc}", "error")


def start_fanqie_crawl(rank_definition_id: int, request_key: str, limit: int = 30,
                       *, with_detail_backfill: bool = True) -> dict[str, Any]:
    """Queue an enabled Fanqie board for structured direct ingestion."""
    if not 1 <= limit <= 30:
        raise HTTPException(422, detail="Fanqie limit must be between 1 and 30.")
    connection = connect()
    task_id = str(uuid.uuid4())
    scope_key = f"crawl:fanqie:{rank_definition_id}"
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT task_id,status FROM web_task WHERE request_key=%s", (request_key,))
            replay = cursor.fetchone()
            if replay:
                connection.rollback()
                return {"task_id": replay["task_id"], "status": replay["status"], "replayed": True}
            cursor.execute(
                """SELECT rd.definition_code FROM rank_definition rd JOIN platform p USING(platform_id)
                   WHERE rd.rank_definition_id=%s AND p.platform_code='fanqie'
                     AND rd.is_active=1 AND rd.execute_supported=1""",
                (rank_definition_id,),
            )
            target = cursor.fetchone()
            if not target:
                raise HTTPException(422, detail="The selected Fanqie target is missing, inactive, or not enabled for execution.")
            cursor.execute(
                """INSERT INTO web_task
                   (task_id,task_type,entity_id,scope_key,active_slot,request_key,status,phase,created_at_utc)
                   VALUES (%s,'platform_crawl',%s,%s,1,%s,'queued','queued',%s)""",
                (task_id, str(rank_definition_id), scope_key, request_key, utcnow()),
            )
        connection.commit()
    except IntegrityError:
        connection.rollback()
        raise HTTPException(409, detail={"message": "该榜单范围已有任务正在执行", "active_task": get_active_task(scope_key)})
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
    _append_log(task_id, f"Queued Fanqie board {target['definition_code']}; limit={limit}; detail backfill={with_detail_backfill}.")
    WORKER_POOL.submit(_run_fanqie_crawl, task_id, rank_definition_id,
                       target["definition_code"], limit, with_detail_backfill)
    return {"task_id": task_id, "status": "queued", "replayed": False}


def _run_fanqie_crawl(task_id: str, rank_definition_id: int, code: str,
                      limit: int, with_detail_backfill: bool) -> None:
    batch_key = f"webtask:{task_id}"
    try:
        _set_task(task_id, status="running", phase="crawling", started=True)
        _append_log(task_id, "Calling the Fanqie crawler; structured rows go directly to the unified adapter and ingestion service.")
        command = [sys.executable, "-m", "ingestion.cli", "crawl-fanqie-direct",
                   "--rank-definition-code", code, "--batch-key", batch_key,
                   "--limit", str(limit), "--machine"]
        if not with_detail_backfill:
            command.append("--no-detail-backfill")
        result_code, result, cancelled = _run_command(task_id, command)
        if cancelled:
            _set_task(task_id, status="cancelled", phase="cancelled", finished=True)
            return
        if result_code not in (0, 2) or result is None:
            raise RuntimeError(f"Fanqie direct crawl subprocess failed (exit={result_code})")
        connection = connect()
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT crawl_task_id FROM crawl_task WHERE idempotency_key=%s",
                               (f"fanqie:{code}:{batch_key}",))
                row = cursor.fetchone()
                crawl_task_id = int(row["crawl_task_id"]) if row else None
        finally:
            connection.close()
        if not crawl_task_id or result.get("task_status") not in ("complete", "partial"):
            raise RuntimeError(result.get("error") or "Fanqie ingestion returned no successful crawl batch")
        status = "partial" if result.get("task_status") == "partial" or result.get("failed_rows", 0) else "succeeded"
        _set_task(task_id, status=status, phase=status, result=result,
                  crawl_task_id=crawl_task_id, finished=True)
        details = result.get("detail_backfill") or {}
        _append_log(task_id, f"Fanqie board complete: discovered={result.get('crawler_rows', 0)}, saved={result.get('saved_rows', 0)}, "
                    f"new identities={result.get('new_identity_count', 0)}, failed={result.get('failed_rows', 0)}; "
                    f"detail candidates={details.get('input_rows', 0)}, updated={details.get('updated_rows', 0)}, "
                    f"detail failures={details.get('failed_rows', 0)}")
    except Exception as exc:
        _set_task(task_id, status="failed", phase="failed", error=str(exc), finished=True)
        _append_log(task_id, f"Fanqie crawl failed: {exc}", "error")


def get_active_task(scope_key: str) -> dict[str, Any] | None:
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT task_id,task_type,status,phase,created_at_utc FROM web_task WHERE scope_key=%s AND active_slot=1 LIMIT 1",
                (scope_key,),
            )
            return cursor.fetchone()
    finally:
        connection.close()


def get_check(check_id: str) -> dict[str, Any] | None:
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """SELECT c.*, t.status AS task_status, t.phase, t.started_at_utc,
                          t.finished_at_utc, t.error_text AS task_error,
                          p.plan_id, p.plan_status, p.plan_version, p.expires_at_utc
                   FROM `update_check` c JOIN web_task t ON t.task_id=c.web_task_id
                   LEFT JOIN `update_plan` p USING(check_id)
                   WHERE c.check_id=%s""",
                (check_id,),
            )
            row = cursor.fetchone()
            if not row:
                return None
            row["result_json"] = _decode_json(row.get("result_json"))
            return row
    finally:
        connection.close()


def _plan_expired(plan: dict[str, Any], now: datetime | None = None) -> bool:
    expires_at = plan.get("expires_at_utc")
    return bool(expires_at and expires_at <= (now or utcnow()))


def get_plan(plan_id: str) -> dict[str, Any] | None:
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """SELECT p.*, c.check_status, c.candidate_file, c.candidate_sha256 AS check_sha256,
                          rd.execute_supported,
                          c.result_json AS check_result
                   FROM `update_plan` p JOIN `update_check` c USING(check_id)
                   JOIN rank_definition rd ON rd.rank_definition_id=c.rank_definition_id
                   WHERE p.plan_id=%s""",
                (plan_id,),
            )
            row = cursor.fetchone()
            if row:
                row["payload_json"] = _decode_json(row["payload_json"])
                row["check_result"] = _decode_json(row["check_result"])
                if row["plan_status"] == "ready" and _plan_expired(row):
                    row["plan_status"] = "expired"
            return row
    finally:
        connection.close()


def cancel_plan(plan_id: str) -> dict[str, Any]:
    """Cancel a ready or expired plan without creating an ingestion task."""
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT plan_status,expires_at_utc FROM `update_plan` WHERE plan_id=%s FOR UPDATE", (plan_id,))
            plan = cursor.fetchone()
            if not plan:
                raise HTTPException(404, detail="Update plan not found")
            status = plan["plan_status"]
            if status == "ready" and _plan_expired(plan):
                status = "expired"
            if status not in ("ready", "expired"):
                raise HTTPException(409, detail=f"Plan in {status} state cannot be cancelled")
            cursor.execute("UPDATE `update_plan` SET plan_status='cancelled',completed_at_utc=%s WHERE plan_id=%s", (utcnow(), plan_id))
        connection.commit()
        return {"plan_id": plan_id, "plan_status": "cancelled"}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _validate_plan_file(plan: dict[str, Any]) -> Path:
    expires = plan["expires_at_utc"]
    if expires < utcnow():
        raise HTTPException(409, detail="更新计划已过期，请重新检查")
    candidate = Path(plan["candidate_file"]).resolve()
    allowed_dir = (APP_ROOT / "exports" / "update_checks").resolve()
    try:
        candidate.relative_to(allowed_dir)
    except ValueError:
        raise HTTPException(409, detail="候选文件路径校验失败")
    if not candidate.is_file() or sha256_file(candidate) != plan["candidate_sha256"]:
        raise HTTPException(409, detail="候选文件已变更或丢失，请重新检查")
    return candidate


def _create_execution_task(plan: dict[str, Any], request_key: str, retry_of: str | None = None) -> dict[str, Any]:
    if not plan.get("execute_supported"):
        raise HTTPException(422, detail="该榜单目标未开放正式采集；请等待适配并验证完成")
    if _plan_expired(plan):
        raise HTTPException(409, detail="Update plan expired; run a new check before retrying")
    candidate = _validate_plan_file(plan)
    if plan["plan_status"] == "executing" and plan.get("latest_task_id"):
        return {"task_id": plan["latest_task_id"], "status": "running", "replayed": True}
    valid_states = {"ready", "failed"} if retry_of else {"ready"}
    if plan["plan_status"] not in valid_states:
        raise HTTPException(409, detail=f"当前计划状态为 {plan['plan_status']}，不能执行")

    task_id = str(uuid.uuid4())
    now = utcnow()
    payload = plan["payload_json"] or {}
    scope_key = f"execute:{payload.get('platform_code', 'fanqie')}:{payload.get('rank_definition_id', plan['check_id'])}"
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT task_id,status FROM web_task WHERE request_key=%s", (request_key,))
            replay = cursor.fetchone()
            if replay:
                connection.rollback()
                return {"task_id": replay["task_id"], "status": replay["status"], "replayed": True}
            cursor.execute(
                """INSERT INTO web_task
                   (task_id,task_type,entity_id,scope_key,active_slot,request_key,
                    status,phase,retry_of_task_id,created_at_utc)
                   VALUES (%s,'execute_plan',%s,%s,1,%s,'queued','queued',%s,%s)""",
                (task_id, plan["plan_id"], scope_key, request_key, retry_of, now),
            )
            cursor.execute(
                """UPDATE `update_plan` SET plan_status='executing',latest_task_id=%s,
                     confirmed_at_utc=COALESCE(confirmed_at_utc,%s)
                   WHERE plan_id=%s""",
                (task_id, now, plan["plan_id"]),
            )
        connection.commit()
    except IntegrityError:
        connection.rollback()
        connection.close()
        active = get_active_task(scope_key)
        raise HTTPException(409, detail={"message": "同一榜单范围已有执行任务", "active_task": active})
    except Exception:
        connection.rollback()
        connection.close()
        raise
    else:
        connection.close()
    _append_log(task_id, "用户已确认更新计划，入库任务已排队")
    WORKER_POOL.submit(_run_execution, task_id, plan["plan_id"], candidate, int(plan["plan_version"]))
    return {"task_id": task_id, "status": "queued", "replayed": False}


def execute_plan(plan_id: str, request_key: str) -> dict[str, Any]:
    plan = get_plan(plan_id)
    if not plan:
        raise HTTPException(404, detail="更新计划不存在")
    return _create_execution_task(plan, request_key)


def _run_execution(task_id: str, plan_id: str, candidate: Path, plan_version: int) -> None:
    try:
        _set_task(task_id, status="running", phase="importing", started=True)
        _append_log(task_id, f"Starting confirmed candidate import: {candidate.name}")
        plan = get_plan(plan_id)
        if not plan:
            raise RuntimeError(f"Update plan {plan_id} no longer exists")
        if int(plan.get("plan_version") or 0) != plan_version:
            raise RuntimeError(f"Update plan {plan_id} version changed before execution")
        payload = plan.get("payload_json") or {}
        rank_definition_code = payload.get("rank_definition_code")
        if not rank_definition_code:
            raise RuntimeError(f"Update plan {plan_id} has no rank definition code")
        platform_code = payload.get("platform_code", "fanqie")
        if platform_code == "jjwxc":
            command = [sys.executable, "-m", "ingestion.cli", "import-jinjiang-candidate",
                       str(candidate), "--batch-key", f"webplan:{plan_id}:v{plan_version}",
                       "--rank-definition-code", rank_definition_code, "--machine"]
        else:
            command = [
                sys.executable, "-m", "ingestion.cli", "import-fanqie-csv",
                str(candidate), "--batch-key", f"webplan:{plan_id}:v{plan_version}",
                "--rank-definition-code", rank_definition_code, "--machine",
            ]
        code, result, cancelled = _run_command(task_id, command)
        if cancelled:
            _finish_execution(task_id, plan_id, "cancelled", "Execution cancelled", result)
            return
        if code not in (0, 2) or result is None:
            raise RuntimeError(f"Ingestion subprocess failed (exit={code})")
        crawl_task_id = _find_crawl_task(plan_id, plan_version, rank_definition_code, platform_code)
        web_status = "partial" if result.get("task_status") == "partial" or result.get("failed_rows", 0) else "succeeded"
        _finish_execution(task_id, plan_id, web_status, None, result, crawl_task_id)
        _append_log(
            task_id,
            f"Import finished: saved {result.get('saved_rows', 0)} rows, "
            f"failed {result.get('failed_rows', 0)} rows",
        )
    except Exception as exc:
        _finish_execution(task_id, plan_id, "failed", str(exc), None)
        _append_log(task_id, f"Import failed: {exc}", "error")

def _find_crawl_task(plan_id: str, version: int, rank_definition_code: str, platform_code: str = "fanqie") -> int | None:
    prefix = "jinjiang" if platform_code == "jjwxc" else "fanqie"
    idempotency = f"{prefix}:{rank_definition_code}:webplan:{plan_id}:v{version}"
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT crawl_task_id FROM crawl_task WHERE idempotency_key=%s", (idempotency,))
            row = cursor.fetchone()
            return int(row["crawl_task_id"]) if row else None
    finally:
        connection.close()


def _finish_execution(task_id: str, plan_id: str, status: str, error: str | None,
                      result: Any, crawl_task_id: int | None = None) -> None:
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """UPDATE web_task SET status=%s,phase=%s,active_slot=NULL,
                     finished_at_utc=%s,error_text=%s,result_json=%s,crawl_task_id=%s
                   WHERE task_id=%s""",
                (status, status, utcnow(), error, _json(result) if result is not None else None, crawl_task_id, task_id),
            )
            cursor.execute(
                "UPDATE `update_plan` SET plan_status=%s,completed_at_utc=%s WHERE plan_id=%s",
                ("completed" if status in ("succeeded", "partial") else status, utcnow(), plan_id),
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def cancel_task(task_id: str) -> dict[str, Any]:
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT status FROM web_task WHERE task_id=%s FOR UPDATE", (task_id,))
            row = cursor.fetchone()
            if not row:
                raise HTTPException(404, detail="任务不存在")
            if row["status"] not in ("queued", "running"):
                raise HTTPException(409, detail=f"任务已处于 {row['status']} 状态，不能取消")
            cursor.execute("UPDATE web_task SET cancel_requested=1 WHERE task_id=%s", (task_id,))
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
    _append_log(task_id, "收到用户取消请求", "warning")
    return {"task_id": task_id, "cancel_requested": True}


def retry_task(task_id: str, request_key: str) -> dict[str, Any]:
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT * FROM web_task WHERE task_id=%s", (task_id,))
            task = cursor.fetchone()
            if not task:
                raise HTTPException(404, detail="任务不存在")
            if task["task_type"] != "execute_plan" or task["status"] != "failed" or task["crawl_task_id"]:
                raise HTTPException(409, detail="仅允许重试尚未产生正式入库记录的失败执行任务")
            plan_id = task["entity_id"]
    finally:
        connection.close()
    plan = get_plan(plan_id)
    if not plan:
        raise HTTPException(404, detail="原更新计划不存在")
    try:
        result = _create_execution_task(plan, request_key, retry_of=task_id)
    except HTTPException:
        raise
    _append_log(task_id, f"已创建重试任务 {result['task_id']}")
    return result


def get_task(task_id: str) -> dict[str, Any] | None:
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT * FROM web_task WHERE task_id=%s", (task_id,))
            row = cursor.fetchone()
            if row:
                row["result_json"] = _decode_json(row.get("result_json"))
            return row
    finally:
        connection.close()


def list_tasks(*, status: str | None = None, task_type: str | None = None, page: int = 1, page_size: int = 25) -> dict[str, Any]:
    filters = []
    params: list[Any] = []
    if status:
        filters.append("status=%s")
        params.append(status)
    if task_type:
        filters.append("task_type=%s")
        params.append(task_type)
    where = " WHERE " + " AND ".join(filters) if filters else ""
    page_size = max(1, min(int(page_size), 100))
    page = max(1, int(page))
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) AS total FROM web_task" + where, tuple(params))
            total = int(cursor.fetchone()["total"])
            cursor.execute(
                "SELECT * FROM web_task" + where + " ORDER BY created_at_utc DESC LIMIT %s OFFSET %s",
                tuple(params + [page_size, (page - 1) * page_size]),
            )
            rows = cursor.fetchall()
            for row in rows:
                row["result_json"] = _decode_json(row.get("result_json"))
        return {"items": rows, "page": page, "page_size": page_size, "total": total}
    finally:
        connection.close()


def task_logs(task_id: str, after: int = 0, limit: int = 200) -> list[dict[str, Any]]:
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT task_id FROM web_task WHERE task_id=%s", (task_id,))
            if not cursor.fetchone():
                raise HTTPException(404, detail="任务不存在")
            cursor.execute(
                "SELECT sequence_no,log_level,message,occurred_at_utc FROM web_task_log WHERE task_id=%s AND sequence_no>%s ORDER BY sequence_no LIMIT %s",
                (task_id, max(0, int(after)), max(1, min(int(limit), 1000))),
            )
            return cursor.fetchall()
    finally:
        connection.close()
