idf_component_register(SRCS main.c esp32_serial_transport.c
                    INCLUDE_DIRS "."
                    REQUIRES driver esp_timer esp_system freertos micro_ros_espidf_component
                    )
