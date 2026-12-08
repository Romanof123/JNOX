"""Offscreen hardware Vulkan renderer for the JNOX host bridge.

Requires the host graphics driver and the Python package vulkan==1.3.275.1.
The same core 1.0 graphics pipeline is legal at every requested API level.
"""

from contextlib import ExitStack
from pathlib import Path


class Unsupported(RuntimeError):
    """The requested profile is unavailable on this loader or physical GPU."""


def _version(vk, version):
    return f"{vk.VK_VERSION_MAJOR(version)}.{vk.VK_VERSION_MINOR(version)}.{vk.VK_VERSION_PATCH(version)}"


def _choose_gpu(vk, instance, requested):
    hardware = (vk.VK_PHYSICAL_DEVICE_TYPE_DISCRETE_GPU, vk.VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU)
    devices = []
    for gpu in vk.vkEnumeratePhysicalDevices(instance):
        props = vk.vkGetPhysicalDeviceProperties(gpu)
        if props.deviceType not in hardware or props.apiVersion < requested:
            continue
        for index, family in enumerate(vk.vkGetPhysicalDeviceQueueFamilyProperties(gpu)):
            if family.queueCount and family.queueFlags & vk.VK_QUEUE_GRAPHICS_BIT:
                devices.append((hardware.index(props.deviceType), gpu, props, index))
                break
    if not devices:
        raise Unsupported(f"No hardware graphics queue supports Vulkan {_version(vk, requested)}")
    _, gpu, props, index = min(devices, key=lambda item: item[0])
    return gpu, props, index


def _allocate(vk, device, gpu, requirements, flags, allocations):
    props = vk.vkGetPhysicalDeviceMemoryProperties(gpu)
    for index in range(props.memoryTypeCount):
        if requirements.memoryTypeBits & (1 << index) and (props.memoryTypes[index].propertyFlags & flags) == flags:
            info = vk.VkMemoryAllocateInfo(allocationSize=requirements.size, memoryTypeIndex=index)
            memory = vk.vkAllocateMemory(device, info, None)
            allocations.callback(vk.vkFreeMemory, device, memory, None)
            return memory
    raise RuntimeError(f"No compatible Vulkan memory type for memory flags {flags:#x}")


def _rect(vk, x, width):
    return vk.VkRect2D(offset=vk.VkOffset2D(x=x, y=0), extent=vk.VkExtent2D(width=width, height=8))


def _render(vk, device, gpu, family, left, right, allocations, resources):
    def create(factory, destructor, info):
        handle = factory(device, info, None)
        resources.callback(destructor, device, handle, None)
        return handle

    fmt = vk.VK_FORMAT_R8G8B8A8_UNORM
    extent = vk.VkExtent3D(width=8, height=8, depth=1)
    aspect = vk.VK_IMAGE_ASPECT_COLOR_BIT
    image = create(vk.vkCreateImage, vk.vkDestroyImage, vk.VkImageCreateInfo(
        imageType=vk.VK_IMAGE_TYPE_2D, format=fmt, extent=extent, mipLevels=1, arrayLayers=1,
        samples=vk.VK_SAMPLE_COUNT_1_BIT, tiling=vk.VK_IMAGE_TILING_OPTIMAL,
        usage=vk.VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT | vk.VK_IMAGE_USAGE_TRANSFER_SRC_BIT,
        sharingMode=vk.VK_SHARING_MODE_EXCLUSIVE, initialLayout=vk.VK_IMAGE_LAYOUT_UNDEFINED))
    memory = _allocate(vk, device, gpu, vk.vkGetImageMemoryRequirements(device, image), 0, allocations)
    vk.vkBindImageMemory(device, image, memory, 0)
    view = create(vk.vkCreateImageView, vk.vkDestroyImageView, vk.VkImageViewCreateInfo(
        image=image, viewType=vk.VK_IMAGE_VIEW_TYPE_2D, format=fmt,
        subresourceRange=vk.VkImageSubresourceRange(aspectMask=aspect, levelCount=1, layerCount=1)))
    staging = create(vk.vkCreateBuffer, vk.vkDestroyBuffer, vk.VkBufferCreateInfo(
        size=256, usage=vk.VK_BUFFER_USAGE_TRANSFER_DST_BIT, sharingMode=vk.VK_SHARING_MODE_EXCLUSIVE))
    host_flags = vk.VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | vk.VK_MEMORY_PROPERTY_HOST_COHERENT_BIT
    mapped_mem = _allocate(vk, device, gpu, vk.vkGetBufferMemoryRequirements(device, staging), host_flags, allocations)
    vk.vkBindBufferMemory(device, staging, mapped_mem, 0)

    attachment = vk.VkAttachmentDescription(
        format=fmt, samples=vk.VK_SAMPLE_COUNT_1_BIT, loadOp=vk.VK_ATTACHMENT_LOAD_OP_CLEAR,
        storeOp=vk.VK_ATTACHMENT_STORE_OP_STORE, stencilLoadOp=vk.VK_ATTACHMENT_LOAD_OP_DONT_CARE,
        stencilStoreOp=vk.VK_ATTACHMENT_STORE_OP_DONT_CARE, initialLayout=vk.VK_IMAGE_LAYOUT_UNDEFINED,
        finalLayout=vk.VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL)
    subpass = vk.VkSubpassDescription(pipelineBindPoint=vk.VK_PIPELINE_BIND_POINT_GRAPHICS,
        pColorAttachments=[vk.VkAttachmentReference(attachment=0, layout=vk.VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL)])
    to_copy = vk.VkSubpassDependency(srcSubpass=0, dstSubpass=vk.VK_SUBPASS_EXTERNAL,
        srcStageMask=vk.VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT, dstStageMask=vk.VK_PIPELINE_STAGE_TRANSFER_BIT,
        srcAccessMask=vk.VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT, dstAccessMask=vk.VK_ACCESS_TRANSFER_READ_BIT)
    render_pass = create(vk.vkCreateRenderPass, vk.vkDestroyRenderPass, vk.VkRenderPassCreateInfo(
        pAttachments=[attachment], pSubpasses=[subpass], pDependencies=[to_copy]))
    framebuffer = create(vk.vkCreateFramebuffer, vk.vkDestroyFramebuffer, vk.VkFramebufferCreateInfo(
        renderPass=render_pass, pAttachments=[view], width=8, height=8, layers=1))
    layout = create(vk.vkCreatePipelineLayout, vk.vkDestroyPipelineLayout, vk.VkPipelineLayoutCreateInfo(
        pPushConstantRanges=[vk.VkPushConstantRange(stageFlags=vk.VK_SHADER_STAGE_FRAGMENT_BIT, size=16)]))
    stages = []
    for suffix, stage in (("vert", vk.VK_SHADER_STAGE_VERTEX_BIT), ("frag", vk.VK_SHADER_STAGE_FRAGMENT_BIT)):
        code = Path(__file__).with_name(f"vk_host.{suffix}.spv").read_bytes()
        module = create(vk.vkCreateShaderModule, vk.vkDestroyShaderModule,
                        vk.VkShaderModuleCreateInfo(codeSize=len(code), pCode=code))
        stages.append(vk.VkPipelineShaderStageCreateInfo(stage=stage, module=module, pName="main"))

    pipeline_info = vk.VkGraphicsPipelineCreateInfo(
        pStages=stages, layout=layout, renderPass=render_pass, subpass=0, basePipelineIndex=-1,
        pVertexInputState=vk.VkPipelineVertexInputStateCreateInfo(),
        pInputAssemblyState=vk.VkPipelineInputAssemblyStateCreateInfo(topology=vk.VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST),
        pViewportState=vk.VkPipelineViewportStateCreateInfo(
            pViewports=[vk.VkViewport(width=8, height=8, minDepth=0, maxDepth=1)], scissorCount=1),
        pRasterizationState=vk.VkPipelineRasterizationStateCreateInfo(
            polygonMode=vk.VK_POLYGON_MODE_FILL, cullMode=vk.VK_CULL_MODE_NONE,
            frontFace=vk.VK_FRONT_FACE_COUNTER_CLOCKWISE, lineWidth=1),
        pMultisampleState=vk.VkPipelineMultisampleStateCreateInfo(rasterizationSamples=vk.VK_SAMPLE_COUNT_1_BIT),
        pColorBlendState=vk.VkPipelineColorBlendStateCreateInfo(
            pAttachments=[vk.VkPipelineColorBlendAttachmentState(colorWriteMask=0xf)]),
        pDynamicState=vk.VkPipelineDynamicStateCreateInfo(pDynamicStates=[vk.VK_DYNAMIC_STATE_SCISSOR]))
    pipeline = vk.vkCreateGraphicsPipelines(device, vk.VK_NULL_HANDLE, 1, [pipeline_info], None)[0]
    resources.callback(vk.vkDestroyPipeline, device, pipeline, None)
    pool = create(vk.vkCreateCommandPool, vk.vkDestroyCommandPool, vk.VkCommandPoolCreateInfo(queueFamilyIndex=family))
    cmd = vk.vkAllocateCommandBuffers(device, vk.VkCommandBufferAllocateInfo(
        commandPool=pool, level=vk.VK_COMMAND_BUFFER_LEVEL_PRIMARY, commandBufferCount=1))[0]
    vk.vkBeginCommandBuffer(cmd, vk.VkCommandBufferBeginInfo(flags=vk.VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT))
    clear = vk.VkClearValue(color=vk.VkClearColorValue(float32=[0, 0, 1, 1]))
    vk.vkCmdBeginRenderPass(cmd, vk.VkRenderPassBeginInfo(renderPass=render_pass, framebuffer=framebuffer,
        renderArea=_rect(vk, 0, 8), pClearValues=[clear]), vk.VK_SUBPASS_CONTENTS_INLINE)
    vk.vkCmdBindPipeline(cmd, vk.VK_PIPELINE_BIND_POINT_GRAPHICS, pipeline)
    for x, rgb in ((0, left), (4, right)):
        color = vk.ffi.new("float[4]", [value / 255 for value in rgb] + [1.0])
        vk.vkCmdSetScissor(cmd, 0, 1, [_rect(vk, x, 4)])
        vk.vkCmdPushConstants(cmd, layout, vk.VK_SHADER_STAGE_FRAGMENT_BIT, 0, 16, color)
        vk.vkCmdDraw(cmd, 3, 1, 0, 0)
    vk.vkCmdEndRenderPass(cmd)
    copy = vk.VkBufferImageCopy(imageSubresource=vk.VkImageSubresourceLayers(aspectMask=aspect, layerCount=1),
                                imageExtent=extent)
    vk.vkCmdCopyImageToBuffer(cmd, image, vk.VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, staging, 1, [copy])
    barrier = vk.VkMemoryBarrier(srcAccessMask=vk.VK_ACCESS_TRANSFER_WRITE_BIT, dstAccessMask=vk.VK_ACCESS_HOST_READ_BIT)
    vk.vkCmdPipelineBarrier(cmd, vk.VK_PIPELINE_STAGE_TRANSFER_BIT, vk.VK_PIPELINE_STAGE_HOST_BIT, 0,
                            1, [barrier], 0, None, 0, None)
    vk.vkEndCommandBuffer(cmd)
    fence = create(vk.vkCreateFence, vk.vkDestroyFence, vk.VkFenceCreateInfo())
    queue = vk.vkGetDeviceQueue(device, family, 0)
    vk.vkQueueSubmit(queue, 1, [vk.VkSubmitInfo(pCommandBuffers=[cmd])], fence)
    try:
        vk.vkWaitForFences(device, 1, [fence], True, 5_000_000_000)
    except vk.VkTimeout:
        # Submitted resources must stay alive until the device is idle.
        vk.vkDeviceWaitIdle(device)
        raise
    mapped = vk.vkMapMemory(device, mapped_mem, 0, 256, 0)
    try:
        return bytes(mapped)
    finally:
        vk.vkUnmapMemory(device, mapped_mem)


def draw(api, major, minor, profile, left, right):
    """Request a Vulkan API level and return the physical-device limit, identity and GPU readback."""
    if api != "vk" or major != 1 or minor not in range(5) or profile != "default":
        raise Unsupported(f"Unknown Vulkan request {api!r} {major}.{minor} {profile!r}")
    for rgb in (left, right):
        if len(rgb) != 3 or any(type(value) is not int or not 0 <= value <= 255 for value in rgb):
            raise ValueError("Expected three integer RGB components in [0, 255]")
    import vulkan as vk
    requested = vk.VK_MAKE_VERSION(major, minor, 0)
    # A 1.0 loader does not export vkEnumerateInstanceVersion.
    available = vk.vkEnumerateInstanceVersion() if hasattr(vk.lib, "vkEnumerateInstanceVersion") else vk.VK_MAKE_VERSION(1, 0, 0)
    if available < requested:
        raise Unsupported(f"Vulkan loader maximum {_version(vk, available)}")
    app = vk.VkApplicationInfo(pApplicationName="JNOX graphics bridge", apiVersion=requested)
    with ExitStack() as lifetime:
        instance = vk.vkCreateInstance(vk.VkInstanceCreateInfo(pApplicationInfo=app), None)
        lifetime.callback(vk.vkDestroyInstance, instance, None)
        gpu, props, family = _choose_gpu(vk, instance, requested)
        queue_info = vk.VkDeviceQueueCreateInfo(queueFamilyIndex=family, pQueuePriorities=[1.0])
        device = vk.vkCreateDevice(gpu, vk.VkDeviceCreateInfo(pQueueCreateInfos=[queue_info]), None)
        lifetime.callback(vk.vkDestroyDevice, device, None)
        with ExitStack() as allocations, ExitStack() as resources:
            pixels = _render(vk, device, gpu, family, left, right, allocations, resources)
        renderer = f"{props.deviceName} (PCI {props.vendorID:04x}:{props.deviceID:04x})"
        return _version(vk, props.apiVersion), renderer, pixels
