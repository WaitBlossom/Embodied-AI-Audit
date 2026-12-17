cmake_minimum_required(VERSION 3.5)
include($ENV{IDF_PATH}/tools/cmake/project.cmake)
# 排除不需要的组件，避免拉取 github 大体积子模块（bt/esp_wifi 等）
set(EXCLUDE_COMPONENTS bt openthread esp_wifi esp_phy mqtt esp_mqtt protobuf-c cmock unity spiffs)
project(s2_esp32)
