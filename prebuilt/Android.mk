LOCAL_PATH := $(call my-dir)
include $(CLEAR_VARS)
    LOCAL_MODULE := miui_prebuilt
    LOCAL_MODULE_TAGS := optional
    LOCAL_MODULE_CLASS := ETC
    LOCAL_MODULE_PATH := $(TARGET_RECOVERY_ROOT_OUT)
    LOCAL_HOST_REQUIRED_MODULES := depmod
    LOCAL_POST_INSTALL_CMD += \
        mkdir -p $(TARGET_RECOVERY_ROOT_OUT)/vendor $(TARGET_RECOVERY_ROOT_OUT)/twres/images/Default/About; \
        cp -rf $(LOCAL_PATH)/vendor $(TARGET_RECOVERY_ROOT_OUT)/; \
        cp -f $(LOCAL_PATH)/maintainer.png $(TARGET_RECOVERY_ROOT_OUT)/twres/images/Default/About/maintainer.png; \
        echo "Calling depmod on miui_prebuilt (1.1 + 6.18-gki)"; \
        $(DEPMOD) -b $(TARGET_RECOVERY_ROOT_OUT)/vendor 1.1; \
        ln -sfn 1.1 $(TARGET_RECOVERY_ROOT_OUT)/vendor/lib/modules/6.18-gki;
include $(BUILD_PHONY_PACKAGE)
