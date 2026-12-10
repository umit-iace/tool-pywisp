## config
stm32_fetch_cmsis(F4)
stm32_fetch_hal(F4)

find_package(CMSIS COMPONENTS STM32F401RC REQUIRED)
find_package(HAL COMPONENTS STM32F401RC REQUIRED)

add_executable(stm ${PROJECT_SOURCES} f4.cpp)

target_compile_options(stm PUBLIC
    # -fanalyzer
    -Wall
    # -Wextra
)

target_compile_features(stm PRIVATE cxx_std_17)

target_include_directories(stm PUBLIC .
	../inc
)

target_link_options(stm PUBLIC
	LINKER:--print-memory-usage
)

# tool-libs-stm, tool-libs-stm-uart and the CMSIS/HAL modules they need
tool_libs_stm_link(stm STM32F401RC uart)
target_link_libraries(stm
	# clock setup in f4.cpp
	HAL::STM32::F4::PWREx
	STM32::NoSys
	Eigen3::Eigen
)

add_custom_target(upload
	openocd -f interface/stlink.cfg -f target/stm32f4x.cfg -c "program stm.elf verify reset exit"
	DEPENDS stm
)
add_custom_target(upload_ota
    COMMAND arm-none-eabi-objcopy -O binary stm.elf stm.bin
    COMMAND echo uploading with curl to $(UPLOAD)
    COMMAND curl -v -F "update=@stm.bin" $(UPLOAD)/updateSTM
    DEPENDS stm
    BYPRODUCTS stm.bin
    VERBATIM
)
