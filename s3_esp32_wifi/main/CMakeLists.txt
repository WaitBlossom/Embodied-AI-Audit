idf_component_register(SRCS main.c
                    INCLUDE_DIRS "."
                    REQUIRES esp_wifi esp_netif esp_event nvs_flash driver esp_timer esp_system freertos micro_ros_espidf_component
                    )
