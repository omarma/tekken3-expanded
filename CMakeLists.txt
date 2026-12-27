cmake_minimum_required(VERSION 3.20)
project(Tekken3Recomp LANGUAGES C CXX)

# Tekken 3 Expanded.exe, the double-click way to play on Windows: the setup
# builds it and copies it beside Setup Tekken 3.cmd (launcher/setup_backend.py).
# Defined before runtime.cmake so none of the game's build settings reach it.
# tools/ps2/ttt_fmv.c, the converter of Unknown's TTT ending (tools/ps2/ttt_fmv.py):
# the setup builds it on demand, with the game's compiler.
add_executable(ttt-fmv EXCLUDE_FROM_ALL tools/ps2/ttt_fmv.c)
set_target_properties(ttt-fmv PROPERTIES RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}")
if(NOT WIN32)
    target_link_libraries(ttt-fmv PRIVATE m)
endif()

if(WIN32)
    add_executable(tekken3-play WIN32 launcher/bootstrap.c)
    target_link_libraries(tekken3-play PRIVATE user32 shell32)
    set_target_properties(tekken3-play PROPERTIES RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}")
    # The T3E icon (launcher/icon.rc) on both executables, when a resource
    # compiler is there; without one they keep the default icon.
    include(CheckLanguage)
    check_language(RC)
    if(CMAKE_RC_COMPILER)
        enable_language(RC)
        target_sources(tekken3-play PRIVATE launcher/icon.rc)
    endif()
endif()

set(PSXRECOMP_ROOT "${CMAKE_CURRENT_SOURCE_DIR}/psxrecomp" CACHE PATH
    "Path to psxrecomp")

# --- Opt-in product surfaces (OFF by default in the framework) -------------
# Scaffold prompts / flags fill these. Without recomp-ui, PSX_RECOMP_UI is OFF.
# Setup-host CI requires WIZARD_CMAKE_BLOCK / ENABLE_SETUP_WIZARD (FORCE_SETUP_HOST
# alone does not open first-run / Generate & rebuild).
# recomp-ui submodule present (PSX_RECOMP_UI defaults ON).
# Full netplay UI — enable after adding recomp-ui + testing:
# if(EXISTS "${PSXRECOMP_ROOT}/lib/recomp-net/CMakeLists.txt")
#     set(PSX_NETPLAY ON CACHE BOOL "…" FORCE)
# endif()
set(PSX_SETUP_WIZARD ON CACHE BOOL
    "Advertise first-run setup wizard + Generate & rebuild in recomp-ui" FORCE)
include("${PSXRECOMP_ROOT}/runtime/runtime.cmake")

option(TEKKEN3_BUILD_RECOMP_RUNTIME
    "Build the legacy hybrid recompilation/reference executable" ON)
if(TEKKEN3_BUILD_RECOMP_RUNTIME)
psxrecomp_add_game_runtime(psx-runtime
    # ENABLE_NETPLAY_IF_PRESENT
    # NETPLAY_LOBBY_URL "ws://netplay.retcomm.net:8765"
    ENABLE_SETUP_WIZARD
    WINDOW_TITLE "Tekken 3 Expanded"
    DEFAULT_GAME_CONFIG_PATH "game.toml"
    MAX_PLAYERS 2
    # LAUNCHER_BOXART "${CMAKE_CURRENT_SOURCE_DIR}/launcher_assets/img/boxart.tga"
    GEN_MARKER "generated/SLUS_004.02_dispatch.c"
    GEN_FULL_GLOB "generated/SLUS_004.02_full_*.c"
    CODEGEN_SETUP_SOURCES "${CMAKE_CURRENT_SOURCE_DIR}/codegen_setup.c"
)

# Game-owned visual enhancements are trusted static plugins.  Package
# manifests can select them, but never load native code from an archive.
if(EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/generated/SLUS_004.02_dispatch.c"
   AND NOT PSXRECOMP_FORCE_SETUP_HOST)
target_sources(psx-runtime PRIVATE
    "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_widescreen_mod.c"
    "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_fight_camera.c"
    "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_nina_skin_mod.c"
    "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_xiaoyu_skin_mod.c"
    "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_anna_skin_mod.c"
    "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_kuma_skin_mod.c"
    "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_unlock_characters_mod.c"
    "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_difficulty_mod.c"
    "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_main_menu.c"
    "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_select_name.c"
    "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_game_options.c"
    "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_stage_source.c"
    "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_stage_select.c"
    "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_bgm_select.c"
    "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_round_music.c"
    "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_arcade_hud.c"
    "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_new_skin_mods.c"
    "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_selector_timer_mod.c"
    "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_high_vram_test.c"
    "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_arcade_stages.c"
    "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_arcade_cameras.c"
    # The mod's log: one line per event on stderr, the trace topics.
    "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_log.c"
    # Where the game is: the scene, the mode, who drives each side (read only).
    "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_context.c"
    # Ogre's hands in the game's cutscene before True Ogre, as on the arcade board.
    "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_ogre_scene.c"
    # The mod's own variables in save states.
    "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_state.c"
)
# A folder of content put beside the game at each link, as mods/<name>.
# MARKER: the file the folder's maker writes last. Without it there is nothing
# to stage, and nothing is declared; with it, a new one links again.
# REPLACE: the staged copy is removed first, so that what the folder no longer
# holds goes too.
function(tekken3_stage_pack folder name)
    cmake_parse_arguments(SP "REPLACE" "MARKER;COMMENT" "" ${ARGN})
    if(SP_MARKER)
        if(NOT EXISTS "${folder}/${SP_MARKER}")
            return()
        endif()
        set_property(TARGET psx-runtime APPEND PROPERTY LINK_DEPENDS "${folder}/${SP_MARKER}")
    endif()
    set(_staged "$<TARGET_FILE_DIR:psx-runtime>/mods/${name}")
    set(_remove "")
    if(SP_REPLACE)
        set(_remove COMMAND ${CMAKE_COMMAND} -E rm -rf "${_staged}")
    endif()
    add_custom_command(TARGET psx-runtime POST_BUILD
        ${_remove}
        COMMAND ${CMAKE_COMMAND} -E copy_directory "${folder}" "${_staged}"
        COMMENT "${SP_COMMENT}"
        VERBATIM)
endfunction()
# Arcade Stages E3: the upper VRAM half's test package, inert unless staged.
option(TEKKEN3_HIGH_VRAM_TEST "Stage the hidden High VRAM Test package" OFF)
if(TEKKEN3_HIGH_VRAM_TEST)
    set(HIGH_VRAM_TEST_PACKAGE "${CMAKE_CURRENT_SOURCE_DIR}/mods/test-packages/tekken3.test.high-vram/1.0.0/manifest.toml")
    set_property(TARGET psx-runtime APPEND PROPERTY LINK_DEPENDS "${HIGH_VRAM_TEST_PACKAGE}")
    add_custom_command(TARGET psx-runtime POST_BUILD
        COMMAND ${CMAKE_COMMAND} -E make_directory "$<TARGET_FILE_DIR:psx-runtime>/mods/packages/tekken3.test.high-vram/1.0.0"
        COMMAND ${CMAKE_COMMAND} -E copy_if_different "${HIGH_VRAM_TEST_PACKAGE}" "$<TARGET_FILE_DIR:psx-runtime>/mods/packages/tekken3.test.high-vram/1.0.0/manifest.toml"
        COMMENT "Staging the hidden High VRAM Test package"
        VERBATIM)
endif()
# Arcade Stages (src/tekken3_arcade_stages.c; its hooks are wrapped below):
# the package, built by default. It does nothing without the stage packs the
# setup makes from the player's tekken3.zip (tools/arcade_stages/install.py),
# staged beside the game as mods/arcade-stages, never committed.
set(ARCADE_STAGES_PACKAGE "${CMAKE_CURRENT_SOURCE_DIR}/mods/local-packages/tekken3.stage.arcade-stages/1.0.0/manifest.toml")
set_property(TARGET psx-runtime APPEND PROPERTY LINK_DEPENDS "${ARCADE_STAGES_PACKAGE}")
add_custom_command(TARGET psx-runtime POST_BUILD
    COMMAND ${CMAKE_COMMAND} -E make_directory "$<TARGET_FILE_DIR:psx-runtime>/mods/packages/tekken3.stage.arcade-stages/1.0.0"
    COMMAND ${CMAKE_COMMAND} -E copy_if_different "${ARCADE_STAGES_PACKAGE}" "$<TARGET_FILE_DIR:psx-runtime>/mods/packages/tekken3.stage.arcade-stages/1.0.0/manifest.toml"
    COMMENT "Staging the Arcade Stages package"
    VERBATIM)
# The arcade stage packs, and TTT's (TTT Stages S3: tools/arcade_stages/pack.py
# --game ttt, from the player's tektagt.zip, drawn by the same engine when the
# TTT1 package's feature ttt-stages is on), are staged with the setup's other
# content below (tools/content_registry.json).
# Tekken-only hooks inside the shared psxrecomp runtime (upstream guards them
# with TEKKEN3_LAUNCHER, which also brings its launcher).
target_compile_definitions(psx-runtime PRIVATE TEKKEN3_RUNTIME=1)

# Rebuild a narrow native camera variant from the current generated routine.
# Exact MIPS/operand guards keep this reproducible without editing guest RAM
# or maintaining a second hand-copied recompiler output file.
find_package(Python3 REQUIRED COMPONENTS Interpreter)
set(TEKKEN3_FIGHT_CAMERA_SOURCE "${CMAKE_CURRENT_BINARY_DIR}/tekken3_fight_camera_generated.c")
add_custom_target(tekken3_fight_camera_codegen
    COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tools/build_fight_camera.py"
        --source "${CMAKE_CURRENT_SOURCE_DIR}/generated/SLUS_004.02_full_26.c"
        --exe "${CMAKE_CURRENT_SOURCE_DIR}/disc/SLUS_004.02"
        --output "${TEKKEN3_FIGHT_CAMERA_SOURCE}"
    BYPRODUCTS "${TEKKEN3_FIGHT_CAMERA_SOURCE}"
    VERBATIM)
add_dependencies(psx-runtime tekken3_fight_camera_codegen)
target_sources(psx-runtime PRIVATE "${TEKKEN3_FIGHT_CAMERA_SOURCE}")
target_include_directories(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src")
set_source_files_properties("${TEKKEN3_FIGHT_CAMERA_SOURCE}" PROPERTIES
    INCLUDE_DIRECTORIES "${CMAKE_CURRENT_SOURCE_DIR}/generated")
# B87: the end-of-round cameras (winner's pose, replay, loser's view) rebuilt
# the same way, with the arcade's constants on a T3 arcade stage
# (src/tekken3_arcade_cameras.c); wrapped further down.
set(TEKKEN3_ARCADE_CAMERAS_SOURCE "${CMAKE_CURRENT_BINARY_DIR}/tekken3_arcade_cameras_generated.c")
add_custom_target(tekken3_arcade_cameras_codegen
    COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tools/build_arcade_cameras.py"
        --generated "${CMAKE_CURRENT_SOURCE_DIR}/generated"
        --exe "${CMAKE_CURRENT_SOURCE_DIR}/disc/SLUS_004.02"
        --output "${TEKKEN3_ARCADE_CAMERAS_SOURCE}"
    BYPRODUCTS "${TEKKEN3_ARCADE_CAMERAS_SOURCE}"
    VERBATIM)
add_dependencies(psx-runtime tekken3_arcade_cameras_codegen)
target_sources(psx-runtime PRIVATE "${TEKKEN3_ARCADE_CAMERAS_SOURCE}")
set_source_files_properties("${TEKKEN3_ARCADE_CAMERAS_SOURCE}" PROPERTIES
    INCLUDE_DIRECTORIES "${CMAKE_CURRENT_SOURCE_DIR}/generated")
# Apple's ld64 has no --wrap, and the option is a hard error there, so every
# wrapped routine below is redirected with the preprocessor instead: the
# defining TU is compiled with -D<sym>=__real_<sym> and the wrapping TU with
# -D__wrap_<sym>=<sym>. Call sites elsewhere still say <sym> and therefore
# reach the wrapper, which is what --wrap does, and a wrapper delegating to
# __real_<sym> still finds the stock routine. Every other platform keeps the
# linker option. WRAPPER names the file that defines __wrap_<sym>; DEFINED_IN
# overrides a defining TU that is not compiled.
#
# The game's own hooks need no call of this: tekken3_collect_wraps, further
# down, reads them from the sources. Only what it cannot read is declared by
# hand, before it: a wrapper that a build step generates (WRAPPER), a stock
# routine compiled somewhere else (DEFINED_IN), a definition inside an #if
# block (under the CMake condition that matches).
function(tekken3_wrap_symbol sym)
    cmake_parse_arguments(TW "" "WRAPPER;DEFINED_IN" "" ${ARGN})
    # Every platform: what is wrapped, and by which file when it was given
    # (the add-ons chain in front of these, tekken3_addon_chain).
    set_property(GLOBAL APPEND PROPERTY TEKKEN3_WRAPPED_SYMS "${sym}")
    if(TW_WRAPPER)
        set_property(GLOBAL PROPERTY TEKKEN3_WRAP_HOLDER_${sym} "${TW_WRAPPER}")
    endif()
    if(TW_DEFINED_IN)
        set_property(GLOBAL PROPERTY TEKKEN3_WRAP_DEF_${sym} "${TW_DEFINED_IN}")
    endif()
    if(NOT APPLE)
        target_link_options(psx-runtime PRIVATE "-Wl,--wrap=${sym}")
        return()
    endif()
    set_property(GLOBAL APPEND PROPERTY TEKKEN3_WRAP_SYMS "${sym}")
    if(TW_WRAPPER)
        set_property(GLOBAL PROPERTY TEKKEN3_WRAP_WRAPPER_${sym} "${TW_WRAPPER}")
    endif()
endfunction()

# The game's hooks, read from its sources: every __wrap_<sym> function defined
# by a source of src/ that this build compiles is wrapped, with the file that
# defines it (tools/collect_wraps.py). A hook is added by writing its
# function; this file is not touched. Called once every target_sources of the
# game is made and before the add-ons, which declare their own.
# The configuration stops, naming the symbol and the file, when the sources
# and the hand-made declarations disagree: a hook defined twice in this build,
# one a generated file wraps too, one declared by hand that nothing defines.
function(tekken3_collect_wraps)
    get_target_property(_sources psx-runtime SOURCES)
    set(_ours "")
    foreach(_source IN LISTS _sources)
        get_filename_component(_path "${_source}" ABSOLUTE)
        get_filename_component(_dir "${_path}" DIRECTORY)
        if(_dir STREQUAL "${CMAKE_CURRENT_SOURCE_DIR}/src" AND _path MATCHES "\\.(c|cpp)$")
            list(APPEND _ours "${_path}")
        endif()
    endforeach()
    # Declared by hand so far: with WRAPPER, a generated file's (not read
    # here); without, one of the sources read here must define it.
    get_property(_by_hand GLOBAL PROPERTY TEKKEN3_WRAPPED_SYMS)
    set(_generated "")
    foreach(_sym IN LISTS _by_hand)
        get_property(_holder GLOBAL PROPERTY TEKKEN3_WRAP_HOLDER_${_sym})
        if(_holder)
            list(APPEND _generated "${_sym}")
        endif()
    endforeach()
    set(_list "${CMAKE_CURRENT_BINARY_DIR}/tekken3_wrap_sources.txt")
    set(_records "${CMAKE_CURRENT_BINARY_DIR}/tekken3_wraps.txt")
    string(REPLACE ";" "\n" _text "${_ours}")
    file(CONFIGURE OUTPUT "${_list}" CONTENT "${_text}\n" @ONLY)
    string(REPLACE ";" "," _known "${_generated}")
    set(_collect "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tools/collect_wraps.py"
        --root "${CMAKE_CURRENT_SOURCE_DIR}" --sources-file "${_list}" "--known=${_known}")
    execute_process(COMMAND ${_collect}
        OUTPUT_VARIABLE _out ERROR_VARIABLE _err RESULT_VARIABLE _rc
        OUTPUT_STRIP_TRAILING_WHITESPACE)
    if(NOT _rc EQUAL 0)
        message(FATAL_ERROR "The game's hooks could not be read from its sources "
            "(tools/collect_wraps.py):\n${_err}")
    endif()
    string(REPLACE "\r" "" _out "${_out}")
    file(CONFIGURE OUTPUT "${_records}" CONTENT "${_out}\n" @ONLY)
    set(_collected "")
    string(REPLACE "\n" ";" _lines "${_out}")
    foreach(_line IN LISTS _lines)
        string(REPLACE "|" ";" _parts "${_line}")
        list(GET _parts 0 _sym)
        list(GET _parts 1 _file)
        list(GET _parts 2 _at)
        list(GET _parts 3 _kind)
        file(RELATIVE_PATH _where "${CMAKE_CURRENT_SOURCE_DIR}" "${_file}")
        list(APPEND _collected "${_sym}")
        if(_sym IN_LIST _generated)
            message(FATAL_ERROR "${_where}:${_at} defines __wrap_${_sym}, and a generated file wraps "
                "${_sym} too (tekken3_wrap_symbol(${_sym} WRAPPER ...) in CMakeLists.txt): one of the "
                "two has to go")
        endif()
        if(_sym IN_LIST _by_hand)
            # Declared by hand for what the sources do not tell; the file is
            # still the one read here.
            set_property(GLOBAL PROPERTY TEKKEN3_WRAP_HOLDER_${_sym} "${_file}")
            if(APPLE)
                set_property(GLOBAL PROPERTY TEKKEN3_WRAP_WRAPPER_${_sym} "${_file}")
            endif()
            get_property(_defined_in GLOBAL PROPERTY TEKKEN3_WRAP_DEF_${_sym})
            if(NOT _defined_in AND _kind STREQUAL "plain")
                message(STATUS "tekken3_wrap_symbol(${_sym}) is no longer needed in CMakeLists.txt: "
                    "${_where} defines __wrap_${_sym}")
            endif()
            continue()
        endif()
        if(_kind STREQUAL "conditional")
            message(FATAL_ERROR "${_where}:${_at}: __wrap_${_sym} is defined inside an #if block, and "
                "nothing here can tell whether this build compiles it. Declare it by hand, under the "
                "CMake condition that matches: tekken3_wrap_symbol(${_sym})")
        endif()
        tekken3_wrap_symbol(${_sym} WRAPPER "${_file}")
    endforeach()
    foreach(_sym IN LISTS _by_hand)
        if(NOT _sym IN_LIST _generated AND NOT _sym IN_LIST _collected)
            message(FATAL_ERROR "CMakeLists.txt: tekken3_wrap_symbol(${_sym}), but no source of src/ "
                "built here defines __wrap_${_sym}: the link would stop on it. Remove the line, or add "
                "the source that defines it to this build")
        endif()
    endforeach()
    list(LENGTH _collected _count)
    list(LENGTH _generated _made)
    message(STATUS "Hooks: ${_count} read from the sources, ${_made} generated")
    # A source edited later may gain or lose a hook: CMake runs again before
    # the build then. Where that is turned off (CMAKE_SUPPRESS_REGENERATION),
    # the build itself stops when the hooks are no longer the ones read here,
    # rather than link a wrapper nothing reaches.
    set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
        ${_ours} "${CMAKE_CURRENT_SOURCE_DIR}/tools/collect_wraps.py")
    set(_checked "${CMAKE_CURRENT_BINARY_DIR}/tekken3_wraps.checked")
    add_custom_command(OUTPUT "${_checked}"
        COMMAND ${_collect} --check "${_records}"
        COMMAND ${CMAKE_COMMAND} -E touch "${_checked}"
        DEPENDS ${_ours} "${CMAKE_CURRENT_SOURCE_DIR}/tools/collect_wraps.py" "${_list}" "${_records}"
        COMMENT "Checking the game's hooks against the configured ones"
        VERBATIM)
    add_custom_target(tekken3_wraps_check DEPENDS "${_checked}")
    add_dependencies(psx-runtime tekken3_wraps_check)
endfunction()

# Resolve every accumulated symbol in one pass and apply the definitions.
function(tekken3_apply_wraps)
    if(NOT APPLE)
        return()
    endif()
    get_property(_syms GLOBAL PROPERTY TEKKEN3_WRAP_SYMS)
    if(NOT _syms)
        return()
    endif()
    string(REPLACE ";" "," _symarg "${_syms}")
    execute_process(
        COMMAND "${Python3_EXECUTABLE}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tools/resolve_wrap_targets.py"
                --root "${CMAKE_CURRENT_SOURCE_DIR}" --symbols "${_symarg}"
                --definitions-only
        OUTPUT_VARIABLE _out ERROR_VARIABLE _err RESULT_VARIABLE _rc
        OUTPUT_STRIP_TRAILING_WHITESPACE)
    if(NOT _rc EQUAL 0)
        message(FATAL_ERROR
            "resolve_wrap_targets.py failed (exit ${_rc}); --wrap emulation "
            "cannot be applied:\n${_err}")
    endif()
    string(REPLACE "\n" ";" _lines "${_out}")
    foreach(_line IN LISTS _lines)
        string(REPLACE "|" ";" _parts "${_line}")
        list(GET _parts 0 _sym)
        list(GET _parts 1 _def)
        set(_wrapper "")
        list(LENGTH _parts _n)
        if(_n GREATER 2)
            list(GET _parts 2 _wrapper)
        endif()
        get_property(_def_override GLOBAL PROPERTY TEKKEN3_WRAP_DEF_${_sym})
        if(_def_override)
            set(_def "${_def_override}")
        endif()
        get_property(_wrapper_override GLOBAL PROPERTY TEKKEN3_WRAP_WRAPPER_${_sym})
        if(_wrapper_override)
            set(_wrapper "${_wrapper_override}")
        endif()
        if(NOT _wrapper)
            message(FATAL_ERROR
                "no wrapper known for ${_sym}: it is defined in ${_def} but "
                "nothing told which file defines __wrap_${_sym}. Pass WRAPPER "
                "to tekken3_wrap_symbol().")
        endif()
        set_property(SOURCE "${_def}" APPEND PROPERTY
            COMPILE_DEFINITIONS "${_sym}=__real_${_sym}")
        set_property(SOURCE "${_wrapper}" APPEND PROPERTY
            COMPILE_DEFINITIONS "__wrap_${_sym}=${_sym}")
    endforeach()
    list(LENGTH _syms _count)
    message(STATUS "Emulated -Wl,--wrap for ${_count} symbol(s) without ld64")
endfunction()

# Add-ons: addons/<id>/addon.cmake, each included once the game's own wraps
# are declared and before the macOS emulation applies them. The setup lists in TEKKEN3_ADDONS_SKIP the ones it leaves out:
# their setup step failed, or the build with them did. On Android too: what
# an add-on stages under mods/ goes into the APK.
set(TEKKEN3_ADDON_API 1)
set(TEKKEN3_ADDONS_SKIP "" CACHE STRING "Add-on ids (addons/<id>/) left out of this build")

# The game's file that defines __wrap_<sym> now: an add-on's that chained in
# front, the WRAPPER given to tekken3_wrap_symbol, else the one source of
# src/ or of the runtime with a definition of it (a line without ';').
function(_tekken3_wrap_holder sym out)
    get_property(_holder GLOBAL PROPERTY TEKKEN3_WRAP_HOLDER_${sym})
    if(NOT _holder)
        file(GLOB _candidates "${CMAKE_SOURCE_DIR}/src/*.c" "${CMAKE_SOURCE_DIR}/src/*.cpp"
             "${CMAKE_SOURCE_DIR}/psxrecomp/runtime/src/*.c" "${CMAKE_SOURCE_DIR}/psxrecomp/runtime/src/*.cpp")
        set(_found "")
        foreach(_f IN LISTS _candidates)
            file(STRINGS "${_f}" _hit REGEX "^[A-Za-z_].*[^A-Za-z0-9_]__wrap_${sym}[ \t]*\\([^;]*$" LIMIT_COUNT 1)
            if(_hit)
                list(APPEND _found "${_f}")
            endif()
        endforeach()
        list(LENGTH _found _n)
        if(NOT _n EQUAL 1)
            message(FATAL_ERROR "tekken3_addon_chain(${sym}): ${_n} sources define __wrap_${sym} (${_found}); "
                "the game's tekken3_wrap_symbol() call needs WRAPPER")
        endif()
        set(_holder "${_found}")
    endif()
    set(${out} "${_holder}" PARENT_SCOPE)
endfunction()

# An add-on's __wrap_<sym> (in WRAPPER) in front of the game's: the source
# holding __wrap_<sym> now is compiled with it renamed CHAIN, which the
# add-on's wrapper calls on to. Another add-on may chain in front of this one
# the same way. When the game does not wrap <sym> (another release, a
# feature off), it is wrapped for the add-on alone and the variable BRIDGED
# names is set TRUE: the add-on's own CHAIN then calls __real_<sym>.
function(tekken3_addon_chain sym)
    cmake_parse_arguments(TC "" "WRAPPER;CHAIN;BRIDGED" "" ${ARGN})
    if(NOT TC_WRAPPER OR NOT TC_CHAIN)
        message(FATAL_ERROR "tekken3_addon_chain(${sym}) needs WRAPPER and CHAIN")
    endif()
    get_property(_wrapped GLOBAL PROPERTY TEKKEN3_WRAPPED_SYMS)
    get_target_property(_links psx-runtime LINK_OPTIONS)
    set(_bridged FALSE)
    if("${sym}" IN_LIST _wrapped OR "-Wl,--wrap=${sym}" IN_LIST _links OR "LINKER:--wrap=${sym}" IN_LIST _links)
        _tekken3_wrap_holder(${sym} _holder)
        set_property(SOURCE "${_holder}" APPEND PROPERTY COMPILE_DEFINITIONS "__wrap_${sym}=${TC_CHAIN}")
        if(APPLE)
            # The emulation gives the symbol's name to the wrapper in front.
            set_property(GLOBAL PROPERTY TEKKEN3_WRAP_WRAPPER_${sym} "${TC_WRAPPER}")
        endif()
    else()
        tekken3_wrap_symbol(${sym} WRAPPER "${TC_WRAPPER}")
        set(_bridged TRUE)
    endif()
    set_property(GLOBAL PROPERTY TEKKEN3_WRAP_HOLDER_${sym} "${TC_WRAPPER}")
    if(TC_BRIDGED)
        set(${TC_BRIDGED} ${_bridged} PARENT_SCOPE)
    endif()
endfunction()

# A folder an add-on's setup made, put beside the game at each build, after
# the game's own staging (which recreates mods/): TO is relative to the
# executable's folder; a FROM not made yet leaves nothing there.
function(tekken3_addon_stage)
    cmake_parse_arguments(TS "" "FROM;TO" "" ${ARGN})
    set_property(GLOBAL APPEND PROPERTY TEKKEN3_ADDON_STAGES "${TS_FROM}|${TS_TO}")
endfunction()

function(_tekken3_include_addon file dir id)
    # Its own scope: what it sets stays its own.
    set(TEKKEN3_ADDON_DIR "${dir}")
    set(TEKKEN3_ADDON_ID "${id}")
    include("${file}")
endfunction()

function(tekken3_include_addons)
    if(CMAKE_PROJECT_INCLUDE MATCHES "addons|tmst")
        message(WARNING "CMAKE_PROJECT_INCLUDE (${CMAKE_PROJECT_INCLUDE}) is an add-on's developer "
            "include: with the add-on hook it may be built in twice. Configure with -UCMAKE_PROJECT_INCLUDE")
    endif()
    file(GLOB _files LIST_DIRECTORIES false "${CMAKE_SOURCE_DIR}/addons/*/addon.cmake")
    set(_ids "")
    foreach(_file IN LISTS _files)
        get_filename_component(_dir "${_file}" DIRECTORY)
        get_filename_component(_id "${_dir}" NAME)
        if(_id IN_LIST TEKKEN3_ADDONS_SKIP)
            message(STATUS "Add-on ${_id}: left out of this build (TEKKEN3_ADDONS_SKIP)")
            continue()
        endif()
        message(STATUS "Add-on ${_id}: ${_file}")
        _tekken3_include_addon("${_file}" "${_dir}" "${_id}")
        list(APPEND _ids "${_id}")
    endforeach()
    set_property(GLOBAL PROPERTY TEKKEN3_ADDONS "${_ids}")
endfunction()

# After the game's own POST_BUILD steps: the add-ons' folders.
function(tekken3_stage_addons)
    get_property(_stages GLOBAL PROPERTY TEKKEN3_ADDON_STAGES)
    if(NOT _stages)
        return()
    endif()
    set(_script "${CMAKE_BINARY_DIR}/tekken3_addon_stage.cmake")
    file(WRITE "${_script}" "file(REMOVE_RECURSE \"\${DST}\")\n"
        "if(IS_DIRECTORY \"\${SRC}\")\n    file(COPY \"\${SRC}/\" DESTINATION \"\${DST}\")\nendif()\n")
    # A plain folder, not $<TARGET_FILE_DIR>: the target below runs before
    # psx-runtime and must not depend on it.
    get_target_property(_game_dir psx-runtime RUNTIME_OUTPUT_DIRECTORY)
    if(NOT _game_dir)
        set(_game_dir "${CMAKE_BINARY_DIR}")
    endif()
    set(_commands "")
    foreach(_stage IN LISTS _stages)
        string(REPLACE "|" ";" _parts "${_stage}")
        list(GET _parts 0 _from)
        list(GET _parts 1 _to)
        list(APPEND _commands COMMAND ${CMAKE_COMMAND} "-DSRC=${_from}" "-DDST=${_game_dir}/${_to}" -P "${_script}")
    endforeach()
    # After a link (the framework recreates mods/ then), and at every build
    # without one: an add-on's setup may have remade its folders since.
    add_custom_command(TARGET psx-runtime POST_BUILD ${_commands}
        COMMENT "Staging the add-ons' folders" VERBATIM)
    add_custom_target(tekken3_addons_stage ${_commands}
        COMMENT "Staging the add-ons' folders" VERBATIM)
    add_dependencies(psx-runtime tekken3_addons_stage)
endfunction()

# Hooks declared by hand: their wrappers are written into the build folder by
# a build step, where tekken3_collect_wraps cannot read them.
# Apple's ld64 has no --wrap, and the option is a hard error there. The
# regenerated camera variant is a complete replacement: build_fight_camera.py
# renames the stock definition to __wrap_func_80064E10, nothing calls
# __real_func_80064E10, and every reference lives in the dispatch table. So
# reproduce --wrap with the preprocessor: move the stock definition aside in
# its own shard, and let the variant take the name the call sites use. Other
# platforms keep the linker option.
tekken3_wrap_symbol(func_80064E10 WRAPPER "${TEKKEN3_FIGHT_CAMERA_SOURCE}")
# B87: the end-of-round cameras, complete replacements built by
# tools/build_arcade_cameras.py (as the fight camera's). B110: not the
# loser's view (0x8006875C, 0x8006895C), the PS1's.
foreach(_arccam func_80046270 func_80046460 func_80046464 func_800465BC func_800686B0 func_8006870C
        func_8006953C func_80069414)
    tekken3_wrap_symbol(${_arccam} WRAPPER "${TEKKEN3_ARCADE_CAMERAS_SOURCE}")
endforeach()
set_property(TARGET psx-runtime APPEND PROPERTY LINK_DEPENDS
    "${CMAKE_CURRENT_SOURCE_DIR}/mods/preloaded/packages/tekken3.enhancement.true-widescreen/1.0.0/manifest.toml")

# TTT1 characters. The code needs no game data to build; the characters come
# from the player's own ROM (tools/ttt1_import.py, tools/ttt1_stage_roster.py)
# and the mod stays idle until they are staged.
option(TEKKEN3_TTT1_CHARACTERS "Build the TTT1 characters mod" ON)
if(TEKKEN3_TTT1_CHARACTERS)
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_ttt1_mod.c")
    # Glows on the grafted models: Yoshimitsu's sword, the Supercharge (red on DR moves), their sparks.
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_ttt1_glows.c")
    # Natives on their TTT1 models, the Devil Jin easter egg, Jin's DR body.
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_ttt1_native_models.c")
    # The Embu (attract mode) with guests and natives on their TTT1 models.
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_ttt1_embu.c")
    # Command icons, COMMAND LIST, COMBO TRAINING and ATTACK DATA of the grafted fighters.
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_ttt1_practice.c")
    # Wings and hands of the grafted models.
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_ttt1_hands.c")
    # Faces of the grafted models: expressions, reflections, the natives' faces and cries.
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_ttt1_faces.c")
    # Weapons, tail, hilt and accessory springs of the grafted models.
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_ttt1_accessories.c")
    # The joints of a bare body worked out in the pose drawn: shoulders, one light.
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_ttt1_joints.c")
    # Readers of a guest's model files.
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_ttt1_model_files.c")
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_ttt1_renderer.c")
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_ttt1_motion.c")
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_ttt1_combat.c")
    # The strong-hit effects (32 x 32 guest packs, TTT Hitspark, PS2 EFFECTS).
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_hit_effects.c")
    # The CPU's spacing table and Tekken Force's boss routes, with rows for the guests.
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_ttt1_cpu.c")
    # Dark Resurrection's move cameras on a DR moveset (<prefix>-camera.txt).
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_dr_camera.c")
    # The hands of a model on its DR moves (<prefix>-hands.bin).
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_dr_hands.c")
    # DR's finger movements on a TTT1 model's hands (<prefix>-hands-P<n>.bin).
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_dr_hand_shapes.c")
    # A DR move's reactions on its victim: in the air, on the floor, as they end.
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_dr_reactions.c")
    # What a DR move changes while it plays: the reach of its hits, its attributes.
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_dr_moves.c")
    # Tekken 5 DR Content, the mod that lets the DR content in (mods/local-packages/tekken3.character.dr).
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_dr_content.c")
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_jin_omen.c")
    # Unknown's wolf spirit, drawn after her from the cinematics' 0x8003B4F8 wrapper (F08).
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_ttt1_wolf.c")
    # Devil's and Angel's PS2 laser: textures in the upper VRAM half, the LASERS row.
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_ttt1_ps2_laser.c")
    # Unknown's PS2 katana and dagger (F29), from the same pack, drawn by the renderer's blade.
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_ttt1_ps2_weapons.c")
    set(TTT1_COMBAT_HOOKS "${CMAKE_CURRENT_BINARY_DIR}/tekken3_ttt1_combat_generated.c")
    set(TTT1_PUSH_HOOKS "${CMAKE_CURRENT_BINARY_DIR}/tekken3_ttt1_push_generated.c")
    add_custom_target(tekken3_ttt1_combat_codegen
        COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tools/build_ttt1_combat_hooks.py"
            --root "${CMAKE_CURRENT_SOURCE_DIR}" --output "${TTT1_COMBAT_HOOKS}"
        BYPRODUCTS "${TTT1_COMBAT_HOOKS}" "${TTT1_PUSH_HOOKS}" VERBATIM)
    add_dependencies(psx-runtime tekken3_ttt1_combat_codegen)
    target_sources(psx-runtime PRIVATE "${TTT1_COMBAT_HOOKS}" "${TTT1_PUSH_HOOKS}")
    set_source_files_properties("${CMAKE_CURRENT_SOURCE_DIR}/generated/SLUS_004.02_full_04.c" PROPERTIES HEADER_FILE_ONLY TRUE)
    set_source_files_properties("${TTT1_COMBAT_HOOKS}" "${TTT1_PUSH_HOOKS}" PROPERTIES
        INCLUDE_DIRECTORIES "${CMAKE_CURRENT_SOURCE_DIR}/generated")
    # By hand: generated wrappers (tools/build_ttt1_combat_hooks.py).
    tekken3_wrap_symbol(func_8002F3AC WRAPPER "${TTT1_COMBAT_HOOKS}")
    tekken3_wrap_symbol(func_8003F098 WRAPPER "${TTT1_COMBAT_HOOKS}")
    tekken3_wrap_symbol(func_8002DE24 WRAPPER "${TTT1_COMBAT_HOOKS}")
    tekken3_wrap_symbol(func_8002D9E8 WRAPPER "${TTT1_COMBAT_HOOKS}")
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_ttt1_voices.c")
    # TTT stage music (TTT Stages S5), mixed by the voices' spu_render wrapper.
    # Its file is made from the player's tektagt.zip
    # (tools/ttt_stages/music_install.py), and their PS2 version (BGM SELECT:
    # REMIXED) and Devil's and Angel's PS2 laser textures from the player's TTT
    # PS2 disc: staged with the setup's other content below.
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_ttt_music.c")
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_ttt1_sfx.c")
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_ttt1_selector.c")
    # Natives on their TTT1 moves, chosen on the selector's MOVESET card
    # (src/tekken3_native_moves.c), drawn in the display list 8007E0B8 hands over.
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_native_moves.c")
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_ttt1_roster.c")
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_ttt1_catalog.c")
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_ttt1_tiles.c")
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_ttt1_modes.c")
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_ttt1_fight_setup.c")
    # The cinematic engine's hooks (TTT Cinematics: the TTT endings and Embu),
    # and phase 20's reload (0x8002A40C, src/tekken3_native_moves.c).
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_cine_hooks.c")
    # The cinematic engine: .cine files played on a frame loop of its own.
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_cine.c")
    # Its close shots' floor: the PS1 floor's tiles near the camera, drawn in pieces.
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_cine_floor.c")
    # Its actors' polygons behind the camera, left out at the end of each part.
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_cine_near.c")
    # The half of a fighter's quad the body renderer drops with the whole quad, put back at the end of each part.
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_bent_quads.c")
    # Its extra actors (`extra`): copies of a fighter's model with their own pose and place.
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_cine_actors.c")
    # Its props (`prop`): objects held or set down, from the PS2 effects' props pack.
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_cine_props.c")
    # Its trigger table (mods/ttt-cinematics/triggers.txt): event -> .cine.
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_cine_trigger.c")
    # ... whose movie= lines play a movie of Tekken 3's format in place of the ending movie.
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_cine_movie.c")
    # ... and loads its own scene: arena and fighters, from anywhere.
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_cine_scene.c")
    # ... and changes an actor's character in the middle of it (`swap`): files kept, served at once.
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_cine_swap.c")
    # By hand, for DEFINED_IN alone (their wrappers are in src/): shard 04 is
    # HEADER_FILE_ONLY here; TTT1_PUSH_HOOKS compiles its copy.
    tekken3_wrap_symbol(func_80031BFC DEFINED_IN "${TTT1_PUSH_HOOKS}")
    tekken3_wrap_symbol(func_8003172C DEFINED_IN "${TTT1_PUSH_HOOKS}")
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_ttt1_records.c")
    # Who a player is, one record a player, which the mod's questions of who
    # a player is read.
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_player.c")
else()
    # What the always-built code calls in the mod's sources (B88,
    # tools/test_ttt1_off_link.py).
    # Its runtime hooks (spu_*: the fighter's name at the cabinet selector,
    # mixed here as the mod's voices mix it) are read from it as the mod's
    # are from its own sources: one of the two is built, never both.
    target_sources(psx-runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src/tekken3_ttt1_off.c")
endif()

# Every hook the sources added above define: functions of the game
# (__wrap_func_800XXXXX) and of the runtime (__wrap_spu_render...) alike.
tekken3_collect_wraps()
tekken3_include_addons()
tekken3_apply_wraps()

# A dynamic developer build can import the bundled Clang C++ runtime.  Stage it
# when that actually happens; production builds use PSX_STATIC_RUNTIME and need
# no non-system DLLs beside the executable.
if(WIN32 AND NOT PSX_STATIC_RUNTIME)
    get_filename_component(_tekken3_compiler_bin "${CMAKE_CXX_COMPILER}" DIRECTORY)
    foreach(_tekken3_runtime_dll IN ITEMS libc++.dll libunwind.dll)
        if(EXISTS "${_tekken3_compiler_bin}/${_tekken3_runtime_dll}")
            add_custom_command(TARGET psx-runtime POST_BUILD
                COMMAND ${CMAKE_COMMAND} -E copy_if_different
                    "${_tekken3_compiler_bin}/${_tekken3_runtime_dll}"
                    "$<TARGET_FILE_DIR:psx-runtime>/${_tekken3_runtime_dll}"
                VERBATIM
            )
        endif()
    endforeach()
elseif(WIN32)
    add_custom_command(TARGET psx-runtime POST_BUILD
        COMMAND ${CMAKE_COMMAND} -E rm -f
            "$<TARGET_FILE_DIR:psx-runtime>/libc++.dll"
            "$<TARGET_FILE_DIR:psx-runtime>/libunwind.dll"
        VERBATIM
    )
endif()

# Stage the reviewed Tekken-specific catalog after the framework catalog.  The
# framework's own POST_BUILD step recreates mods/, so ordering this command
# here preserves both catalogs and also removes stale game packages.
add_custom_command(TARGET psx-runtime POST_BUILD
    COMMAND ${CMAKE_COMMAND} -E rm -rf
        "$<TARGET_FILE_DIR:psx-runtime>/mods/packages/tekken3.enhancement.true-widescreen"
    COMMAND ${CMAKE_COMMAND} -E copy_directory
        "${CMAKE_CURRENT_SOURCE_DIR}/mods/preloaded/packages"
        "$<TARGET_FILE_DIR:psx-runtime>/mods/packages"
    # Yoshimitsu Forest HD, removed (the arcade stages replace it): after the
    # copy, since an update unpacked over an older folder keeps its package in
    # mods/preloaded, and its plugin is no longer built (B86, GH#108, GH#137).
    COMMAND ${CMAKE_COMMAND} -E rm -rf
        "$<TARGET_FILE_DIR:psx-runtime>/mods/packages/tekken3.visual.forest-hd"
        "$<TARGET_FILE_DIR:psx-runtime>/mods/forest-hd"
    # Jin's red lightning, replaced by TTT Hitspark (its effects in mods/ttt1):
    # after the copy too, for the same reason (F12).
    COMMAND ${CMAKE_COMMAND} -E rm -rf
        "$<TARGET_FILE_DIR:psx-runtime>/mods/packages/tekken3.visual.jin-ttt1-hit-effect"
        "$<TARGET_FILE_DIR:psx-runtime>/mods/jin-ttt1-hit-effect"
    COMMENT "Staging Tekken 3 built-in mod catalog"
    VERBATIM
)
tekken3_stage_pack("${CMAKE_CURRENT_SOURCE_DIR}/mods/assets/nina-white-satin" nina-white-satin
    COMMENT "Staging Nina White Satin textures")
tekken3_stage_pack("${CMAKE_CURRENT_SOURCE_DIR}/mods/assets/xiaoyu-cherry-blossom" xiaoyu-cherry-blossom
    COMMENT "Staging Xiaoyu Cherry Blossom Ribbon textures")
tekken3_stage_pack("${CMAKE_CURRENT_SOURCE_DIR}/mods/assets/anna-jessica-rabbit" anna-jessica-rabbit
    COMMENT "Staging Anna Jessica Rabbit textures")
# Arcade CPU levels come from the player's own ROMs (tools/difficulty/import.py):
# staged with the setup's other content below, only when the import has been run.
file(GLOB TEKKEN3_GALLERY_ASSETS CONFIGURE_DEPENDS
    "${CMAKE_CURRENT_SOURCE_DIR}/mods/assets/outfit-menu/*")
file(GLOB TEKKEN3_KUMA_ASSETS CONFIGURE_DEPENDS
    "${CMAKE_CURRENT_SOURCE_DIR}/mods/assets/kuma-polar-bear/*")
set_property(TARGET psx-runtime APPEND PROPERTY LINK_DEPENDS ${TEKKEN3_KUMA_ASSETS}
    "${CMAKE_CURRENT_SOURCE_DIR}/mods/preloaded/packages/tekken3.skin.kuma-polar-bear/1.0.0/manifest.toml")
tekken3_stage_pack("${CMAKE_CURRENT_SOURCE_DIR}/mods/assets/kuma-polar-bear" kuma-polar-bear
    COMMENT "Staging Kuma Polar Bear textures")
# Eddy Monochrome, Julia Blue Turquoise, Heihachi Tiger Coat (upstream v0.1.3).
foreach(_new_skin IN ITEMS eddy-monochrome julia-blue heihachi-tiger-coat)
    file(GLOB _new_skin_assets CONFIGURE_DEPENDS "${CMAKE_CURRENT_SOURCE_DIR}/mods/assets/${_new_skin}/*")
    set_property(TARGET psx-runtime APPEND PROPERTY LINK_DEPENDS ${_new_skin_assets}
        "${CMAKE_CURRENT_SOURCE_DIR}/mods/preloaded/packages/tekken3.skin.${_new_skin}/1.0.0/manifest.toml")
    tekken3_stage_pack("${CMAKE_CURRENT_SOURCE_DIR}/mods/assets/${_new_skin}" ${_new_skin}
        COMMENT "Staging ${_new_skin} textures")
endforeach()
set_property(TARGET psx-runtime APPEND PROPERTY LINK_DEPENDS ${TEKKEN3_GALLERY_ASSETS})
tekken3_stage_pack("${CMAKE_CURRENT_SOURCE_DIR}/mods/assets/outfit-menu" outfit-menu
    COMMENT "Staging skin gallery artwork and catalog")

# The mod's package, and the TTT1 characters imported locally. The original ROM
# dumps and intermediate files stay private under workspace/.
if(TEKKEN3_TTT1_CHARACTERS)
    set(TTT1_PACKAGE "${CMAKE_CURRENT_SOURCE_DIR}/mods/local-packages/tekken3.character.ttt1/1.0.0/manifest.toml")
    set_property(TARGET psx-runtime APPEND PROPERTY LINK_DEPENDS "${TTT1_PACKAGE}")
    # TTT Cinematics: its data comes from the setup (tools/ttt_cinematics.py).
    set(TTT_CINEMATICS_PACKAGE "${CMAKE_CURRENT_SOURCE_DIR}/mods/local-packages/tekken3.cinematic.ttt-cinematics/1.0.0/manifest.toml")
    set_property(TARGET psx-runtime APPEND PROPERTY LINK_DEPENDS "${TTT_CINEMATICS_PACKAGE}")
    # Tekken 5 DR Content: its data comes from the setup (tools/dr_setup.py, the player's PSP disc).
    set(DR_PACKAGE "${CMAKE_CURRENT_SOURCE_DIR}/mods/local-packages/tekken3.character.dr/1.0.0/manifest.toml")
    set_property(TARGET psx-runtime APPEND PROPERTY LINK_DEPENDS "${DR_PACKAGE}")
    add_custom_command(TARGET psx-runtime POST_BUILD
        COMMAND ${CMAKE_COMMAND} -E rm -rf "$<TARGET_FILE_DIR:psx-runtime>/mods/jun"
            "$<TARGET_FILE_DIR:psx-runtime>/mods/packages/tekken3.character.jun-probe"
        COMMAND ${CMAKE_COMMAND} -E make_directory "$<TARGET_FILE_DIR:psx-runtime>/mods/packages/tekken3.character.ttt1/1.0.0"
        COMMAND ${CMAKE_COMMAND} -E copy_if_different "${TTT1_PACKAGE}" "$<TARGET_FILE_DIR:psx-runtime>/mods/packages/tekken3.character.ttt1/1.0.0/manifest.toml"
        COMMAND ${CMAKE_COMMAND} -E make_directory "$<TARGET_FILE_DIR:psx-runtime>/mods/packages/tekken3.cinematic.ttt-cinematics/1.0.0"
        COMMAND ${CMAKE_COMMAND} -E copy_if_different "${TTT_CINEMATICS_PACKAGE}" "$<TARGET_FILE_DIR:psx-runtime>/mods/packages/tekken3.cinematic.ttt-cinematics/1.0.0/manifest.toml"
        COMMAND ${CMAKE_COMMAND} -E make_directory "$<TARGET_FILE_DIR:psx-runtime>/mods/packages/tekken3.character.dr/1.0.0"
        COMMAND ${CMAKE_COMMAND} -E copy_if_different "${DR_PACKAGE}" "$<TARGET_FILE_DIR:psx-runtime>/mods/packages/tekken3.character.dr/1.0.0/manifest.toml"
        COMMENT "Staging the TTT1 characters, TTT Cinematics and Tekken 5 DR Content packages"
        VERBATIM)
endif()

# The content the setup makes from the player's files, one entry each in
# tools/content_registry.json, staged beside the game as mods/<name> (PC and
# Android), never committed: the folder the setup wrote (tekken3_stage_pack:
# nothing before its marker is there), for stage "always", and for "ttt1" in
# a build with the TTT1 characters (TTT1 guests gathered by
# tools/ttt1_stage_roster.py, switched at the selector; TTT's music, the PS2
# music and effects); for "file", the marker alone. The setup puts the "setup"
# ones there itself.
set(TEKKEN3_CONTENT_REGISTRY "${CMAKE_CURRENT_SOURCE_DIR}/tools/content_registry.json")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${TEKKEN3_CONTENT_REGISTRY}")
# -DTEKKEN3_CONTENT_SKIP=<key>;...: contents this configure leaves out, put beside the game by whoever asks
# (the setup copies the TTT1 catalogue itself, after the Dark Resurrection import that runs beside the
# build). Not kept in the cache: the next configure stages them again.
set(_content_skip "${TEKKEN3_CONTENT_SKIP}")
unset(TEKKEN3_CONTENT_SKIP CACHE)
file(READ "${TEKKEN3_CONTENT_REGISTRY}" _content_registry)
string(JSON _content_count LENGTH "${_content_registry}" contents)
math(EXPR _content_last "${_content_count} - 1")
foreach(_content RANGE ${_content_last})
    string(JSON _content_stage GET "${_content_registry}" contents ${_content} stage)
    string(JSON _content_key GET "${_content_registry}" contents ${_content} key)
    if(_content_stage STREQUAL "setup" OR (_content_stage STREQUAL "ttt1" AND NOT TEKKEN3_TTT1_CHARACTERS)
            OR "${_content_key}" IN_LIST _content_skip)
        continue()
    endif()
    string(JSON _content_made GET "${_content_registry}" contents ${_content} made)
    string(JSON _content_installed GET "${_content_registry}" contents ${_content} installed)
    string(JSON _content_marker GET "${_content_registry}" contents ${_content} marker)
    string(JSON _content_staging GET "${_content_registry}" contents ${_content} staging)
    set(_content_folder "${CMAKE_CURRENT_SOURCE_DIR}/${_content_made}")
    if(_content_stage STREQUAL "file")
        if(EXISTS "${_content_folder}/${_content_marker}")
            set_property(TARGET psx-runtime APPEND PROPERTY LINK_DEPENDS "${_content_folder}/${_content_marker}")
            add_custom_command(TARGET psx-runtime POST_BUILD
                COMMAND ${CMAKE_COMMAND} -E make_directory "$<TARGET_FILE_DIR:psx-runtime>/${_content_installed}"
                COMMAND ${CMAKE_COMMAND} -E copy_if_different "${_content_folder}/${_content_marker}"
                    "$<TARGET_FILE_DIR:psx-runtime>/${_content_installed}/${_content_marker}"
                COMMENT "${_content_staging}"
                VERBATIM)
        endif()
    else()
        string(JSON _content_replace GET "${_content_registry}" contents ${_content} replace)
        string(REGEX REPLACE "^mods/" "" _content_name "${_content_installed}")
        set(_content_mode "")
        if(_content_replace)
            set(_content_mode REPLACE)
        endif()
        tekken3_stage_pack("${_content_folder}" ${_content_name}
            MARKER ${_content_marker} ${_content_mode} COMMENT "${_content_staging}")
    endif()
endforeach()

tekken3_stage_addons()

if(WIN32 AND CMAKE_RC_COMPILER)
    target_sources(psx-runtime PRIVATE launcher/icon.rc)
endif()

# Finder draws a generic icon for a bare Unix executable, there being nowhere
# in one to keep an icon: it gets the T3E icon (packaging/icon.png) in its
# resource fork. TEKKEN3_MACOS_ICON names another PNG or .icns.
if(APPLE)
    set(TEKKEN3_MACOS_ICON "" CACHE FILEPATH
        "PNG or .icns to use as the Finder icon of the built executable")
    if(NOT TEKKEN3_MACOS_ICON)
        set(TEKKEN3_MACOS_ICON "${CMAKE_CURRENT_SOURCE_DIR}/packaging/icon.png")
    endif()
    if(TEKKEN3_MACOS_ICON)
        set_property(TARGET psx-runtime APPEND PROPERTY LINK_DEPENDS
            "${TEKKEN3_MACOS_ICON}")
        add_custom_command(TARGET psx-runtime POST_BUILD
            COMMAND "${CMAKE_CURRENT_SOURCE_DIR}/tools/macos_set_icon.sh"
                    "${TEKKEN3_MACOS_ICON}" "$<TARGET_FILE:psx-runtime>"
            COMMENT "Setting the Finder icon on the executable"
            VERBATIM)
    endif()
endif()

endif()

endif() # Full game enhancements need locally generated game code.
