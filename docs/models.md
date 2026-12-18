# Models and providers

[Back to the README](../README.md)

The model picker selects what to make; the panel below it shows the inputs and settings for that model. Image, video and 3D results share the same history, with each batch’s settings available to reopen.

## Choosing models

Open **Options → Models in the picker** to choose which models appear in the top-left menu. Check a model to add it; changes save immediately. **Include all** selects every model shown by the provider filter, and **Clear all** removes every selection. Hover over a model’s name for its provider and recorded release date.

The initial selection is GPT Image 2. After that, the picker remembers the last model used. Models that allow NSFW output have a separate group under the provider’s name for them, such as **Spicy**. Saved results remain in history when the picker selection changes.

## Inputs and settings

The controls follow the selected model: reference limits, aspect ratios, resolutions, duration, quality and other options appear where supported. Separate tasks, such as image editing, layer decomposition and 3D retexturing, have their own inputs or picker entries. Layer decomposition returns a base image and layers as separate image files; generated 3D models open in the 3D viewer.

For video, **Frames** places images along the timeline, while **References** supplies characters, products or style. Models that extend or process video take a source video in a separate field. The available modes and image limits appear in the panel. See [References and reopening](usage.md#references-and-reopening) for dragging results, extracting frames and restoring a batch.

## Reference slots and tags

The prompt uses `@image 1`, `@image 2`, and so on to name reference slots; `@image1` also works. A tag is outlined in red when its slot is empty, and generation waits until it is filled or the tag is removed. Dragging references into a different order renumbers their tags.

Saved prompts and history keep this common notation. Before submission, the tags are translated into the selected model’s wording and numbered by the images sent, skipping empty slots. Highlighted reference slots mark the images a model gives higher fidelity or priority, as documented by its maker.

## Prices and balances

The price on **Generate** follows the selected settings and count. Billing units depend on the task: output images, output video seconds or source video seconds for processors. A video-processing quote needs the source duration and dimensions as well as the chosen settings.

When the same model is available from several providers, a 💰 marks the cheaper entry at default settings. The line below the picker compares prices for the current selection, and **Switch** loads the cheaper version. **Add key** opens that provider’s key field when a key is needed; saving it loads the model.

The balance below **Generate** belongs to the selected model’s provider. It refreshes when the app opens, after generations and once a minute; ↻ refreshes it immediately.

Account displays and pricing sources differ by provider:

- **WaveSpeed:** prices include current discounts. The balance is shown in US dollars and requires an unlocked key. The discount list in Options shows the discounts already included in quotes.
- **Black Forest Labs:** prices use its published price list. The balance shows credits and their dollar value; Advanced options holds the credit conversion rate and **Show prices in credits** setting.
- **fal:** quotes use endpoint rates and documented billing tiers; final charges appear on the account dashboard. The `API` key preset cannot read the account balance, so the balance line reports that limitation.
- **Venice:** image prices come from Venice's public model list, read again once a day, and include each extra reference image an edit model charges for. Video prices are Venice's own quote for the selected model, length, resolution, shape and audio, reused for the rest of the day. The balance is what the key can spend now: its US dollar, DIEM and bundled credit balances together, since a DIEM pays for one dollar of API use.

## Content controls

The selected model’s safety controls appear with its settings. The **Content filter** for WaveSpeed image and video models starts off. The **Safety tolerance** for Black Forest Labs starts at the least strict level the model accepts and has no off setting. For fal, the available control depends on the model. The **Content filter** for Venice image models also starts off; turned on, Venice blurs images it classifies as adult content. Venice still refuses requests its content policy forbids, and a refused image counts as a prompt rejection. 

## Catalog updates

Hourly checks announce newly listed models and discounts in dialogs. **Options → Check now** runs a check immediately. Announcements include models beyond the current picker catalog.

The launcher reports additions found by the startup model check. Advanced options controls this check.

The new-model check for Black Forest Labs reads its release notes. Price-drop checking for that provider remains unimplemented. Venice's checks read its public model list: a release appears once per model name, and image price drops are checked once a day.
