from __future__ import annotations

import components.runtime as runtime
from components.browser import wait_until_visible
from components.utils import debug_log, normalize_tab_name, ui_log


def get_exact_retail_branch_for_store(store_name: str) -> dict:
	"""
	Returns the exact Retail dropdown branch for our approved stores only.
	This prevents the bot from accidentally matching the wrong store.
	"""
	key = normalize_tab_name(store_name)

	aliases = {
        "STOREA": "STORE_A",
        "STORE_A": "STORE_A",
        "STOREB": "STORE_B",
        "STORE_B": "STORE_B",
        "STOREC": "STORE_C",
        "STORE_C": "STORE_C",
    }

	branch_key = aliases.get(key) or aliases.get(str(store_name).upper().strip())

	if not branch_key or branch_key not in runtime.MY_Retail_BRANCHES:
		allowed = ", ".join(runtime.MY_Retail_BRANCHES.keys())
		raise Exception(f"Store '{store_name}' is not in the approved store list. Allowed stores: {allowed}")

	return runtime.MY_Retail_BRANCHES[branch_key]


def select_branch_by_store_name_click_fallback(page, store_name: str) -> None:
	"""
	Original reliable branch dropdown selection.
	Used only if fast branch selection does not verify.
	"""
	exact_branch = get_exact_retail_branch_for_store(store_name)
	branch_name = exact_branch["name"]
	branch_value = exact_branch["value"]

	dropdown = page.locator(runtime.BRANCH_DROPDOWN_SELECTOR)

	wait_until_visible(dropdown, "branch dropdown")
	dropdown.click()

	branch_items = page.locator("div.branchDropDown div.menu div.item")
	wait_until_visible(branch_items, "branch dropdown options")

	by_value = page.locator(f'div.branchDropDown div.menu div.item[data-value="{branch_value}"]')

	try:
		wait_until_visible(
			by_value,
			f"branch option by ID: {branch_name} ({branch_value})",
			timeout=runtime.SHORT_TIMEOUT_MS,
		)
		by_value.first.click()
		page.wait_for_timeout(500)
		debug_log(f"Selected branch by ID fallback: {branch_name} ({branch_value})")
		return
	except Exception:
		pass

	count = branch_items.count()

	for i in range(count):
		item = branch_items.nth(i)
		text_value = (item.inner_text() or "").strip()

		if normalize_tab_name(text_value) == normalize_tab_name(branch_name):
			item.click()
			page.wait_for_timeout(350)
			debug_log(f"Selected branch by text fallback: {branch_name}")
			return

	raise Exception(f"Could not find approved branch in dropdown: {branch_name} ({branch_value})")


def select_branch_by_store_name_bulk_fast(page, store_name: str) -> bool:
	"""
	Fast branch/store selection.

	Works like fast category selection:
	- opens branch dropdown
	- finds exact branch by data-value
	- clicks it using browser-side events
	- verifies the dropdown selected the right branch
	- returns False so fallback can take over if anything looks wrong
	"""
	exact_branch = get_exact_retail_branch_for_store(store_name)
	branch_name = exact_branch["name"]
	branch_value = exact_branch["value"]

	dropdown = page.locator(runtime.BRANCH_DROPDOWN_SELECTOR)
	wait_until_visible(dropdown, "branch dropdown")
	dropdown.click()

	branch_items = page.locator("div.branchDropDown div.menu div.item[data-value]")
	wait_until_visible(branch_items, "branch dropdown options")

	result = page.evaluate(
		"""
		({branchValue, branchName}) => {
			const dropdown = document.querySelector('div.branchDropDown');

			if (!dropdown) {
				return { ok: false, reason: 'branch dropdown not found' };
			}

			const item = document.querySelector(
				`div.branchDropDown div.menu div.item[data-value="${branchValue}"]`
			);

			if (!item) {
				return { ok: false, reason: 'branch option not found' };
			}

			item.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true, view: window }));
			item.dispatchEvent(new MouseEvent('mouseup', { bubbles: true, cancelable: true, view: window }));
			item.click();

			return { ok: true, reason: '' };
		}
		""",
		{"branchValue": branch_value, "branchName": branch_name},
	)

	if not result.get("ok"):
		debug_log(f"Fast branch selection failed: {result.get('reason')}")
		return False

	page.wait_for_timeout(300)

	verified = page.evaluate(
		"""
		({branchValue, branchName}) => {
			const dropdown = document.querySelector('div.branchDropDown');
			const text = dropdown ? (dropdown.innerText || '') : '';

			const selectedItem =
				document.querySelector(`div.branchDropDown div.menu div.item[data-value="${branchValue}"].active`) ||
				document.querySelector(`div.branchDropDown div.menu div.item[data-value="${branchValue}"].selected`);

			return {
				dropdownText: text,
				hasSelectedClass: !!selectedItem,
				textContainsName: text.toLowerCase().includes(branchName.toLowerCase())
			};
		}
		""",
		{"branchValue": branch_value, "branchName": branch_name},
	)

	if verified.get("hasSelectedClass") or verified.get("textContainsName"):
		debug_log(f"Fast branch selected: {branch_name} ({branch_value})")
		return True

	debug_log(f"Fast branch did not verify: {verified}")
	return False


def select_branch_by_store_name(page, store_name: str) -> None:
	exact_branch = get_exact_retail_branch_for_store(store_name)
	branch_name = exact_branch["name"]
	branch_value = exact_branch["value"]

	ui_log(f"Selecting branch: {branch_name}", "STORE")

	try:
		if select_branch_by_store_name_bulk_fast(page, store_name):
			ui_log(f"Branch selected: {branch_name}", "SUCCESS")
			return

		ui_log(
			f"Fast branch selection did not verify for {branch_name}. Falling back to reliable mode.",
			"WARNING",
		)

	except Exception as exc:
		ui_log(
			f"Fast branch selection failed: {exc}. Falling back to reliable mode.",
			"WARNING",
		)

	select_branch_by_store_name_click_fallback(page, store_name)
	ui_log(f"Branch selected: {branch_name} ({branch_value})", "SUCCESS")
