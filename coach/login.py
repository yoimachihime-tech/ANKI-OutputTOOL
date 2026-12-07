"""AnkiWeb に 1 回だけログインして、同期キーをこの PC に置く(パスワードは置かない)。

使い方: login.bat をダブルクリックし、AnkiWeb のメールとパスワードを入れる。
ログインの後、コーチ用の写しを AnkiWeb から取り寄せる(最初の 1 回だけ。AnkiWeb は書き換えない)。
"""
import getpass
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402


def main() -> None:
    print("AnkiWeb のメールアドレスとパスワードを入れてください(パスワードは保存しません)。")
    user = input("メール: ").strip()
    pw = getpass.getpass("パスワード(画面には出ません): ")
    col = common.open_col()
    try:
        auth = col.sync_login(user, pw, None)
        del pw
        common.save_auth(auth)
        common.log("ログインしました。同期キーを置きました。")
        col, how = common.sync(col, auth, allow_initial_download=True)
        n = col.db.scalar("select count() from cards")
        d = len(col.decks.all_names_and_ids())
        common.log(f"写しの準備ができました({how}): カード {n} 枚・デッキ {d} 個")
    except common.CoachStop as e:
        common.fail(str(e))
    except Exception as e:  # ログインの失敗など
        common.fail(f"{type(e).__name__}: {e}")
    finally:
        try:
            col.close(downgrade=False)
        except Exception:
            pass
    input("終わりました。Enter で閉じます。")


if __name__ == "__main__":
    main()
