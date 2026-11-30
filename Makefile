PLUGIN_DIR_NAME := HelixSR
OUT_DIR := out
ZIP_NAME := HelixSR-Decky.zip

.PHONY: all asi frontend test zip verify clean

all: asi frontend

asi:
	bash asi/build.sh

frontend:
	npm run typecheck && npm run build

test:
	python3 -m unittest discover -s tests -v
	node tests/test_launch_options.mjs
	node tests/test_game_selection.mjs
	node tests/test_dropdown_guard.mjs

zip: all
	rm -rf $(OUT_DIR) $(ZIP_NAME)
	mkdir -p $(OUT_DIR)/$(PLUGIN_DIR_NAME)/dist
	mkdir -p $(OUT_DIR)/$(PLUGIN_DIR_NAME)/bin
	cp plugin.json package.json main.py LICENSE README.md $(OUT_DIR)/$(PLUGIN_DIR_NAME)/
	cp -r py_modules $(OUT_DIR)/$(PLUGIN_DIR_NAME)/
	cp dist/index.js $(OUT_DIR)/$(PLUGIN_DIR_NAME)/dist/
	cp bin/HelixSRDeckyBridge.asi $(OUT_DIR)/$(PLUGIN_DIR_NAME)/bin/
	find $(OUT_DIR)/$(PLUGIN_DIR_NAME) -name "__pycache__" -exec rm -rf {} +
	cd $(OUT_DIR) && zip -r ../$(ZIP_NAME) $(PLUGIN_DIR_NAME)
	rm -rf $(OUT_DIR)
	python3 scripts/verify_zip.py $(ZIP_NAME)

verify: zip

clean:
	rm -rf dist $(OUT_DIR) $(ZIP_NAME)
